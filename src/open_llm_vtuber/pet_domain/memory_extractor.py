"""Automatic long-term memory extraction from a finished conversation window.

Runs after a conversation turn ends (debounced), asks the same LLM that just
talked to extract durable facts about the owner, and saves them directly
through MemoryService.create_memory() with source_type="auto_extract".

This is deliberately independent from the candidate/confirmation flow:
the owner asked for automatic extraction without any frontend confirmation.
Dedup is handled by MemoryService.upsert_memory (user_id+category+normalized_title).
"""

from __future__ import annotations

import json
import re
from typing import Any, AsyncIterator

from loguru import logger

from .memory_service import MEMORY_CATEGORIES, MemoryService, MemoryValidationError

MAX_EXTRACTION_WINDOW = 20
_MARKDOWN_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)
_JSON_ARRAY = re.compile(r"\[.*\]", re.DOTALL)

EXTRACTION_SYSTEM_PROMPT = """你是一个长期记忆提取器。请从下面这段对话窗口中，提取关于主人（用户）的值得长期保存的持久信息。

需要提取的信息类别：
- user_profile：主人的身份、职业、生活状况等稳定资料
- preference：主人的喜好、习惯、口味、作息等偏好
- shared_experience：你和主人共同经历的、值得纪念的事
- promise_and_todo：约定、承诺、待办事项
- pet_life：宠物自己的成长、称号、作品等状态（一般不需要提取）
- artifact：与作品相关的持久信息

不要提取：一次性寒暄、随口说的临时话、与主人无关的内容、模糊不确定的信息。
涉及健康、身份、摄像头观察等隐私内容时，sensitive 必须为 true。

只返回 JSON 数组，不要输出任何其他文字。每一项格式：
{"category": "preference", "title": "简短标题（不超过80字）", "summary": "一句话摘要（不超过500字）", "importance": 3, "sensitive": false}

importance 是 1 到 5 的整数，5 表示最重要。如果没有值得保存的信息，返回 []。
"""


def build_extraction_messages(
    history: list[dict[str, Any]], limit: int = MAX_EXTRACTION_WINDOW
) -> list[dict[str, str]]:
    """Convert the recent chat history window into LLM messages for extraction."""
    messages: list[dict[str, str]] = []
    for msg in history[-limit:]:
        role = msg.get("role")
        content = str(msg.get("content") or "").strip()
        if not content or content.startswith("[Interrupted"):
            continue
        llm_role = {"human": "user", "ai": "assistant"}.get(role)
        if not llm_role:
            continue
        messages.append({"role": llm_role, "content": content})
    return messages


async def collect_llm_text(
    llm: Any, messages: list[dict[str, str]], system: str
) -> str:
    """Collect the full text from a stateless LLM chat_completion stream."""
    stream: AsyncIterator[Any] = llm.chat_completion(messages, system)
    parts: list[str] = []
    async for event in stream:
        if isinstance(event, str):
            parts.append(event)
        elif (
            isinstance(event, dict)
            and event.get("type") == "text_delta"
            and event.get("text")
        ):
            parts.append(event["text"])
    return "".join(parts).strip()


def parse_extraction_json(text: str) -> list[dict[str, Any]]:
    """Parse the LLM's JSON array output, tolerating fences, prose and dict wrappers."""
    if not text:
        return []
    candidate = _MARKDOWN_FENCE.sub("", text).strip()
    match = _JSON_ARRAY.search(candidate)
    if match:
        candidate = match.group(0)
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError:
        logger.warning("记忆提取：LLM 返回无法解析的 JSON，已跳过")
        return []
    if isinstance(data, dict):
        for value in data.values():
            if isinstance(value, list):
                data = value
                break
        else:
            logger.warning("记忆提取：LLM 返回的不是数组，已跳过")
            return []
    if not isinstance(data, list):
        logger.warning("记忆提取：LLM 返回的不是数组，已跳过")
        return []
    return [item for item in data if isinstance(item, dict)]


def _clean_extracted_item(item: dict[str, Any]) -> dict[str, Any]:
    """Normalise one LLM-produced memory item into create_memory kwargs."""
    category = str(item.get("category") or "").strip()
    if category not in MEMORY_CATEGORIES:
        raise MemoryValidationError("未知记忆类别")
    title = str(item.get("title") or "").strip()
    summary = str(item.get("summary") or "").strip()
    if not title or not summary:
        raise MemoryValidationError("提取结果缺少标题或摘要")
    sensitive = bool(item.get("sensitive", False))
    return {
        "category": category,
        "title": title,
        "summary": summary,
        "importance": item.get("importance", 3),
        "privacy_level": "sensitive" if sensitive else "private",
    }


def save_extracted_memories(
    memory_service: MemoryService,
    items: list[dict[str, Any]],
    user_id: str = "default",
) -> int:
    """Save extracted memories directly (no confirmation). Return saved count."""
    saved = 0
    for item in items:
        try:
            kwargs = _clean_extracted_item(item)
        except MemoryValidationError as exc:
            logger.warning(f"记忆提取：跳过无效条目（{exc}）")
            continue
        try:
            memory_service.create_memory(
                user_id=user_id,
                source_type="auto_extract",
                **kwargs,
            )
            saved += 1
        except MemoryValidationError as exc:
            logger.warning(f"记忆提取：保存失败已跳过（{exc}）")
    return saved


async def extract_and_save(
    llm: Any,
    memory_service: MemoryService,
    history: list[dict[str, Any]],
    user_id: str = "default",
) -> int:
    """Run one full automatic extraction pass: LLM -> parse -> save."""
    messages = build_extraction_messages(history)
    if len(messages) < 2:
        logger.info("记忆提取：对话窗口太短，跳过")
        return 0
    try:
        text = await collect_llm_text(llm, messages, EXTRACTION_SYSTEM_PROMPT)
    except Exception as exc:
        logger.warning(f"记忆提取：LLM 调用失败（{exc}）")
        return 0
    items = parse_extraction_json(text)
    if not items:
        logger.info("记忆提取：本轮没有值得保存的信息")
        return 0
    return save_extracted_memories(memory_service, items, user_id)