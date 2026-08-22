from typing import Union, List, Dict, Any, Optional
import asyncio
import json
import os
import time
from loguru import logger
import numpy as np

from .conversation_utils import (
    create_batch_input,
    process_agent_output,
    send_conversation_start_signals,
    process_user_input,
    finalize_conversation_turn,
    cleanup_conversation,
    EMOJI_LIST,
)
from .types import WebSocketSend
from .tts_manager import TTSTaskManager
from ..chat_history_manager import store_message, get_history
from ..service_context import ServiceContext
from ..pet_domain import MemoryService, PetStateRepository
from ..pet_domain.memory_extractor import extract_and_save

# Import necessary types from agent outputs
from ..agent.output_types import SentenceOutput, AudioOutput

# Debounced automatic long-term memory extraction state, keyed by client_uid.
AUTO_MEMORY_IDLE_SECONDS = 3
AUTO_CONSOLIDATE_THRESHOLD = 8
AUTO_CONSOLIDATE_COOLDOWN = 600  # seconds
_auto_memory_tasks: Dict[str, asyncio.Task] = {}
_consolidation_cooldowns: Dict[str, float] = {}


def _is_slai_pet(context: ServiceContext) -> bool:
    """Automatic extraction is a SLAI Pet feature; skip upstream generic characters."""
    return context.character_config.character_name == "小光"


def schedule_auto_memory_extraction(context: ServiceContext, client_uid: str) -> None:
    """Schedule a debounced background extraction when a conversation turn ends."""
    pending = _auto_memory_tasks.get(client_uid)
    if pending and not pending.done():
        pending.cancel()
    _auto_memory_tasks[client_uid] = asyncio.create_task(
        _delayed_auto_extraction(context, client_uid)
    )


async def _delayed_auto_extraction(context: ServiceContext, client_uid: str) -> None:
    try:
        await asyncio.sleep(AUTO_MEMORY_IDLE_SECONDS)
        await run_auto_memory_extraction(context)
    except asyncio.CancelledError:
        pass
    except Exception as exc:
        logger.warning(f"自动记忆提取失败: {exc}")
    finally:
        _auto_memory_tasks.pop(client_uid, None)


async def run_auto_memory_extraction(context: ServiceContext) -> None:
    """Background extraction: no frontend prompt, saves via create_memory(auto_extract)."""
    if not context.history_uid:
        return
    engine = getattr(context, "agent_engine", None)
    llm = getattr(engine, "llm", None) if engine else None
    if llm is None:
        logger.warning("自动记忆提取：未找到 LLM，跳过")
        return
    history = get_history(context.character_config.conf_uid, context.history_uid)
    repository = PetStateRepository(os.getenv("SLAI_PET_DB_PATH", "data/pet.db"))
    memory_service = MemoryService(repository)
    saved = await extract_and_save(llm, memory_service, history)
    if saved:
        logger.info(f"自动记忆提取：本轮保存 {saved} 条长期记忆")
        await _maybe_consolidate_memories(llm, memory_service)


async def _maybe_consolidate_memories(llm: Any, memory_service: MemoryService) -> None:
    """Auto-organise crowded categories in the background, debounced per category."""
    from ..pet_domain.memory_consolidator import consolidate_category
    from ..pet_domain.memory_service import MEMORY_CATEGORIES

    now = time.monotonic()
    for category in MEMORY_CATEGORIES:
        count = len(
            memory_service.list_memories("default", category=category, limit=100)
        )
        if count < AUTO_CONSOLIDATE_THRESHOLD:
            continue
        if (
            _consolidation_cooldowns.get(category, 0.0) + AUTO_CONSOLIDATE_COOLDOWN
            > now
        ):
            continue
        _consolidation_cooldowns[category] = now
        try:
            await consolidate_category(llm, memory_service, "default", category)
        except Exception as exc:
            logger.warning(f"自动记忆整理失败（{category}）: {exc}")


async def process_single_conversation(
    context: ServiceContext,
    websocket_send: WebSocketSend,
    client_uid: str,
    user_input: Union[str, np.ndarray],
    images: Optional[List[Dict[str, Any]]] = None,
    session_emoji: str = np.random.choice(EMOJI_LIST),
    metadata: Optional[Dict[str, Any]] = None,
) -> str:
    """Process a single-user conversation turn

    Args:
        context: Service context containing all configurations and engines
        websocket_send: WebSocket send function
        client_uid: Client unique identifier
        user_input: Text or audio input from user
        images: Optional list of image data
        session_emoji: Emoji identifier for the conversation
        metadata: Optional metadata for special processing flags

    Returns:
        str: Complete response text
    """
    # Create TTSTaskManager for this conversation
    tts_manager = TTSTaskManager()
    full_response = ""  # Initialize full_response here

    try:
        # Send initial signals
        await send_conversation_start_signals(websocket_send)
        logger.info(f"New Conversation Chain {session_emoji} started!")

        # Process user input
        input_text = await process_user_input(
            user_input, context.asr_engine, websocket_send
        )

        # Create batch input
        batch_input = create_batch_input(
            input_text=input_text,
            images=images,
            from_name=context.character_config.human_name,
            metadata=metadata,
        )

        # Store user message (check if we should skip storing to history)
        skip_history = metadata and metadata.get("skip_history", False)
        if context.history_uid and not skip_history:
            store_message(
                conf_uid=context.character_config.conf_uid,
                history_uid=context.history_uid,
                role="human",
                content=input_text,
                name=context.character_config.human_name,
            )

        if skip_history:
            logger.debug("Skipping storing user input to history (proactive speak)")

        logger.info(f"User input: {input_text}")
        if images:
            logger.info(f"With {len(images)} images")

        try:
            # agent.chat yields Union[SentenceOutput, Dict[str, Any]]
            agent_output_stream = context.agent_engine.chat(batch_input)

            async for output_item in agent_output_stream:
                if (
                    isinstance(output_item, dict)
                    and output_item.get("type") == "tool_call_status"
                ):
                    # Handle tool status event: send WebSocket message
                    output_item["name"] = context.character_config.character_name
                    logger.debug(f"Sending tool status update: {output_item}")

                    await websocket_send(json.dumps(output_item))

                elif isinstance(output_item, (SentenceOutput, AudioOutput)):
                    # Handle SentenceOutput or AudioOutput
                    response_part = await process_agent_output(
                        output=output_item,
                        character_config=context.character_config,
                        live2d_model=context.live2d_model,
                        tts_engine=context.tts_engine,
                        websocket_send=websocket_send,  # Pass websocket_send for audio/tts messages
                        tts_manager=tts_manager,
                        translate_engine=context.translate_engine,
                    )
                    # Ensure response_part is treated as a string before concatenation
                    response_part_str = (
                        str(response_part) if response_part is not None else ""
                    )
                    full_response += response_part_str  # Accumulate text response
                else:
                    logger.warning(
                        f"Received unexpected item type from agent chat stream: {type(output_item)}"
                    )
                    logger.debug(f"Unexpected item content: {output_item}")

        except Exception as e:
            logger.exception(
                f"Error processing agent response stream: {e}"
            )  # Log with stack trace
            await websocket_send(
                json.dumps(
                    {
                        "type": "error",
                        "message": f"Error processing agent response: {str(e)}",
                    }
                )
            )
            # full_response will contain partial response before error
        # --- End processing agent response ---

        # Wait for any pending TTS tasks
        if tts_manager.task_list:
            await asyncio.gather(*tts_manager.task_list)
            await websocket_send(json.dumps({"type": "backend-synth-complete"}))

        await finalize_conversation_turn(
            tts_manager=tts_manager,
            websocket_send=websocket_send,
            client_uid=client_uid,
        )

        if context.history_uid and full_response:  # Check full_response before storing
            store_message(
                conf_uid=context.character_config.conf_uid,
                history_uid=context.history_uid,
                role="ai",
                content=full_response,
                name=context.character_config.character_name,
                avatar=context.character_config.avatar,
            )
            logger.info(f"AI response: {full_response}")

        if _is_slai_pet(context) and not skip_history:
            schedule_auto_memory_extraction(context, client_uid)

        return full_response  # Return accumulated full_response

    except asyncio.CancelledError:
        logger.info(f"🤡👍 Conversation {session_emoji} cancelled because interrupted.")
        raise
    except Exception as e:
        logger.error(f"Error in conversation chain: {e}")
        await websocket_send(
            json.dumps({"type": "error", "message": f"Conversation error: {str(e)}"})
        )
        raise
    finally:
        cleanup_conversation(tts_manager, session_emoji)
