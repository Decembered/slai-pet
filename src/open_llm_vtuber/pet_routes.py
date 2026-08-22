"""HTTP endpoints used by the SLAI Pet status panel."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .config_manager.utils import Config
from .pet_domain import (
    ArtifactService,
    MemoryService,
    MemoryValidationError,
    PetStateRepository,
    PetStateService,
    SkillValidationError,
    WorldService,
)
from .pet_live2d import (
    Live2dReactionResolver,
    decorate_reaction_messages,
    render_payload,
)
from .pet_speech import (
    PET_SPEECH_SCHEMA_VERSION,
    PetSpeechBroadcaster,
    pet_speech_broadcaster,
)

PET_EVENT_SCHEMA_VERSION = "1.0"


class PetActionRequest(BaseModel):
    """Shared, validated envelope for every state-changing pet action."""

    user_id: str = Field("default", min_length=1, max_length=128)
    request_id: str | None = Field(None, max_length=128)


class FeedPetRequest(PetActionRequest):
    food: str = Field("小鱼干", min_length=1, max_length=64)


class PlayWithPetRequest(PetActionRequest):
    game: str = Field("追激光笔", min_length=1, max_length=64)


class CleanPetRequest(PetActionRequest):
    method: str = Field("洗澡", min_length=1, max_length=64)


class MemoryCandidateRequest(PetActionRequest):
    category: str = Field(..., min_length=1, max_length=64)
    title: str = Field(..., min_length=1, max_length=80)
    summary: str = Field(..., min_length=1, max_length=500)
    source_type: str = Field("user_statement", min_length=1, max_length=64)
    source_ids: list[str] = Field(default_factory=list, max_length=10)
    confidence: float = Field(1.0, ge=0, le=1)
    importance: int = Field(3, ge=1, le=5)
    privacy_level: str = Field("private", max_length=32)
    tags: list[str] = Field(default_factory=list, max_length=10)
    sensitive: bool = False


class MemoryCreateRequest(MemoryCandidateRequest):
    source_type: str = Field("user_confirmed", min_length=1, max_length=64)


class MemoryUpdateRequest(BaseModel):
    user_id: str = Field("default", min_length=1, max_length=128)
    title: str | None = Field(None, min_length=1, max_length=80)
    summary: str | None = Field(None, min_length=1, max_length=500)
    importance: int | None = Field(None, ge=1, le=5)
    privacy_level: str | None = Field(None, max_length=32)
    pinned: bool | None = None
    tags: list[str] | None = Field(None, max_length=10)


class WritingRequest(PetActionRequest):
    kind: str = Field("letter", min_length=1, max_length=32)
    topic: str = Field(..., min_length=1, max_length=160)
    tone: str = Field("温暖", min_length=1, max_length=32)
    max_length: int = Field(500, ge=80, le=1200)
    source_memory_ids: list[str] = Field(default_factory=list, max_length=10)


class DrawingRequest(PetActionRequest):
    prompt: str = Field(..., min_length=1, max_length=500)
    style: str = Field("温暖插画", min_length=1, max_length=64)
    aspect_ratio: str = Field("1:1", pattern=r"^(1:1|4:3|3:4|16:9)$")


class RhythmRequest(PetActionRequest):
    topic: str = Field(..., min_length=1, max_length=80)
    mood: str = Field("明亮", min_length=1, max_length=32)


class ArtifactUpdateRequest(BaseModel):
    user_id: str = Field("default", min_length=1, max_length=128)
    title: str = Field(..., min_length=1, max_length=80)


def _profile_from_config(config: Config) -> dict[str, object]:
    character = config.character_config
    tts_name = character.tts_config.tts_model
    tts_settings = getattr(character.tts_config, tts_name, None)
    voice = getattr(tts_settings, "voice", "") if tts_settings else ""
    agent_config = getattr(character, "agent_config", None)
    basic_config = (
        getattr(
            getattr(agent_config, "agent_settings", None), "basic_memory_agent", None
        )
        if agent_config
        else None
    )
    provider = getattr(basic_config, "llm_provider", "")
    model_config = (
        getattr(getattr(agent_config, "llm_configs", None), provider, None)
        if provider
        else None
    )
    model = getattr(model_config, "model", "")
    capabilities = [
        "真实状态",
        "自主工具调用",
        "成长记录",
        "真实长期记忆",
        "生活与社交",
        "本地创作",
    ]
    if getattr(model_config, "supports_vision", False):
        capabilities.append("视觉感知")
    return {
        "name": character.character_name,
        "persona": character.conf_name,
        "live2d_model": character.live2d_model_name,
        "voice": voice,
        "model": model,
        "catchphrase": "今天也要闪闪发光！",
        "capabilities": capabilities,
    }


def _messages_for_event(
    event: dict[str, Any],
    live2d_resolver: Live2dReactionResolver | None = None,
) -> list[dict[str, Any]]:
    """Convert a committed domain event into stable browser event messages."""

    payload = event.get("payload", {})
    common = {
        "schema_version": PET_EVENT_SCHEMA_VERSION,
        "sequence": event["sequence"],
        "event_id": event["event_id"],
        "request_id": event["request_id"],
        "user_id": event["user_id"],
        "occurred_at": event["created_at"],
        "action": payload.get("action", event["event_type"]),
    }
    simple_event_types = {
        "MemoryCandidateCreated": "pet_memory_candidate_created",
        "PetMemoryCreated": "pet_memory_created",
        "PetMemoryUpdated": "pet_memory_updated",
        "PetMemoryDeleted": "pet_memory_deleted",
        "PetArtifactCreated": "pet_artifact_created",
    }
    simple_type = simple_event_types.get(event.get("event_type"))
    if simple_type:
        # Only minimal identifiers cross the event stream; private summaries,
        # file paths and generated content stay in their controlled APIs.
        return [{"type": simple_type, **common, **payload}]

    state = payload.get("state_after")
    if not isinstance(state, dict):
        return []
    if event.get("event_type") == "PetLeveledUp":
        return [
            {
                "type": "pet_leveled_up",
                **common,
                "level": payload.get("level"),
                "growth": payload.get("growth", {}),
            }
        ]
    messages = [
        {
            "type": "pet_state_changed",
            **common,
            "changes": payload.get("changes", {}),
            "experience_granted": payload.get("experience_granted", 0),
            "experience_limited": payload.get("experience_limited", False),
            "state": state,
        }
    ]
    reaction = payload.get("reaction")
    if isinstance(reaction, dict):
        messages.append(
            {
                "type": "pet_reaction",
                **common,
                "reaction": reaction,
            }
        )
    growth = payload.get("growth")
    if isinstance(growth, dict):
        messages.append(
            {
                "type": "pet_growth_changed",
                **common,
                "growth": growth,
                "experience_granted": payload.get("experience_granted", 0),
                "experience_limited": payload.get("experience_limited", False),
            }
        )
    return decorate_reaction_messages(messages, live2d_resolver)


def init_pet_routes(
    config: Config,
    service: PetStateService | None = None,
    event_poll_interval: float = 0.25,
    live2d_resolver: Live2dReactionResolver | None = None,
    speech_broadcaster: PetSpeechBroadcaster | None = None,
    world_service: WorldService | None = None,
) -> APIRouter:
    """Create pet routes with an injectable state service for tests."""

    pet_service = service or PetStateService(PetStateRepository("data/pet.db"))
    resolver = live2d_resolver or Live2dReactionResolver.from_model_name(
        str(getattr(config.character_config, "live2d_model_name", "") or "")
    )
    speech = speech_broadcaster or pet_speech_broadcaster
    world = world_service or WorldService(pet_service.repository)
    memory = MemoryService(pet_service.repository)
    artifacts = ArtifactService(
        pet_service.repository,
        pet_service,
        pet_service.repository.database_path.parent / "artifacts",
    )
    router = APIRouter(prefix="/api/pet", tags=["SLAI Pet"])

    @router.get("/state")
    async def get_pet_state(user_id: str = "default") -> dict[str, object]:
        state = pet_service.get_pet_state(user_id)
        return {
            "success": True,
            "profile": _profile_from_config(config),
            "state": state.to_dict(),
            "growth": pet_service.get_pet_growth(user_id).to_dict(),
            "live2d": resolver.capabilities,
        }

    def _with_render(payload: dict[str, object]) -> dict[str, object]:
        render = render_payload(payload.get("reaction"), resolver)
        if render is not None:
            payload["render"] = render
        return payload

    @router.post("/feed")
    async def feed_pet(request: FeedPetRequest) -> dict[str, object]:
        return _with_render(
            pet_service.feed_pet(
                user_id=request.user_id,
                food=request.food,
                request_id=request.request_id,
            ).to_dict()
        )

    @router.post("/play")
    async def play_with_pet(request: PlayWithPetRequest) -> dict[str, object]:
        return _with_render(
            pet_service.play_with_pet(
                user_id=request.user_id,
                game=request.game,
                request_id=request.request_id,
            ).to_dict()
        )

    @router.post("/clean")
    async def clean_pet(request: CleanPetRequest) -> dict[str, object]:
        return _with_render(
            pet_service.clean_pet(
                user_id=request.user_id,
                method=request.method,
                request_id=request.request_id,
            ).to_dict()
        )

    @router.post("/sleep")
    async def put_pet_to_sleep(request: PetActionRequest) -> dict[str, object]:
        return _with_render(
            pet_service.put_pet_to_sleep(
                user_id=request.user_id,
                request_id=request.request_id,
            ).to_dict()
        )

    @router.get("/world")
    async def get_pet_world(user_id: str = "default") -> dict[str, object]:
        """Current world event, background and offline summary."""

        state = pet_service.get_pet_state(user_id)
        return {"success": True, **world.current_world(user_id, state)}

    # ------------------------------------------------------------------
    # user-controlled long-term memory
    # ------------------------------------------------------------------
    @router.get("/memories")
    async def list_memories(
        user_id: str = "default",
        query: str = "",
        category: str | None = None,
        limit: int = 50,
    ) -> dict[str, object]:
        try:
            items = memory.list_memories(
                user_id, query=query, category=category, limit=limit
            )
        except MemoryValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        counts: dict[str, int] = {}
        for item in items:
            counts[item["category"]] = counts.get(item["category"], 0) + 1
        return {
            "success": True,
            "items": items,
            "total": len(items),
            "category_counts": counts,
        }

    @router.post("/memories")
    async def create_memory(request: MemoryCreateRequest) -> dict[str, object]:
        try:
            item = memory.create_memory(
                user_id=request.user_id,
                category=request.category,
                title=request.title,
                summary=request.summary,
                source_type=request.source_type,
                source_ids=request.source_ids,
                confidence=request.confidence,
                importance=request.importance,
                privacy_level=request.privacy_level,
                tags=request.tags,
            )
        except MemoryValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"success": True, "memory": item}

    @router.patch("/memories/{memory_id}")
    async def update_memory(
        memory_id: str, request: MemoryUpdateRequest
    ) -> dict[str, object]:
        try:
            changes = request.model_dump(exclude_none=True, exclude={"user_id"})
            item = memory.update_memory(memory_id, request.user_id, **changes)
        except MemoryValidationError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"success": True, "memory": item}

    @router.delete("/memories/{memory_id}")
    async def delete_memory(
        memory_id: str, user_id: str = "default"
    ) -> dict[str, object]:
        try:
            memory.delete_memory(memory_id, user_id)
        except MemoryValidationError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"success": True, "memory_id": memory_id}

    @router.post("/memories/{memory_id}/pin")
    async def pin_memory(memory_id: str, user_id: str = "default") -> dict[str, object]:
        try:
            item = memory.update_memory(memory_id, user_id, pinned=True)
        except MemoryValidationError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"success": True, "memory": item}

    @router.get("/memory-candidates")
    async def list_memory_candidates(
        user_id: str = "default", status: str = "pending"
    ) -> dict[str, object]:
        return {"success": True, "items": memory.list_candidates(user_id, status)}

    @router.post("/memory-candidates")
    async def save_memory_candidate(
        request: MemoryCandidateRequest,
    ) -> dict[str, object]:
        try:
            candidate = memory.save_candidate(
                user_id=request.user_id,
                category=request.category,
                title=request.title,
                summary=request.summary,
                source_type=request.source_type,
                source_ids=request.source_ids,
                confidence=request.confidence,
                importance=request.importance,
                privacy_level=request.privacy_level,
                tags=request.tags,
                sensitive=request.sensitive,
            )
        except MemoryValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"success": True, "candidate": candidate}

    @router.post("/memory-candidates/{candidate_id}/confirm")
    async def confirm_memory_candidate(
        candidate_id: str, user_id: str = "default"
    ) -> dict[str, object]:
        try:
            item = memory.confirm_candidate(candidate_id, user_id)
        except MemoryValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"success": True, "memory": item}

    @router.post("/memory-candidates/{candidate_id}/reject")
    async def reject_memory_candidate(
        candidate_id: str, user_id: str = "default"
    ) -> dict[str, object]:
        try:
            memory.reject_candidate(candidate_id, user_id)
        except MemoryValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"success": True, "candidate_id": candidate_id}

    # ------------------------------------------------------------------
    # safe Skills and private artifacts
    # ------------------------------------------------------------------
    @router.get("/skills")
    async def list_skills() -> dict[str, object]:
        return {"success": True, "items": artifacts.definitions}

    @router.post("/skills/writing")
    async def create_writing(request: WritingRequest) -> dict[str, object]:
        try:
            return artifacts.create_writing(
                kind=request.kind,
                topic=request.topic,
                tone=request.tone,
                max_length=request.max_length,
                request_id=request.request_id or f"writing-{uuid4()}",
                user_id=request.user_id,
                source_memory_ids=request.source_memory_ids,
            )
        except SkillValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/skills/drawing")
    async def create_drawing(request: DrawingRequest) -> dict[str, object]:
        return artifacts.drawing_unavailable(request.request_id or f"drawing-{uuid4()}")

    @router.post("/skills/rhythm")
    async def create_rhythm(request: RhythmRequest) -> dict[str, object]:
        try:
            return artifacts.create_rhythmic_performance(
                topic=request.topic,
                mood=request.mood,
                request_id=request.request_id or f"rhythm-{uuid4()}",
                user_id=request.user_id,
            )
        except SkillValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/artifacts")
    async def list_artifacts(
        user_id: str = "default", limit: int = 20
    ) -> dict[str, object]:
        return {"success": True, "items": artifacts.list_artifacts(user_id, limit)}

    @router.get("/artifacts/{artifact_id}/content")
    async def get_artifact_content(
        artifact_id: str, user_id: str = "default"
    ) -> FileResponse:
        try:
            artifact = artifacts.get_artifact(artifact_id, user_id)
            path = artifacts.resolve_artifact_path(artifact)
        except SkillValidationError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return FileResponse(
            path,
            media_type=artifact["mime_type"],
            filename=f"{artifact['title']}{path.suffix}",
        )

    @router.patch("/artifacts/{artifact_id}")
    async def rename_artifact(
        artifact_id: str, request: ArtifactUpdateRequest
    ) -> dict[str, object]:
        try:
            artifact = artifacts.rename_artifact(
                artifact_id, request.title, request.user_id
            )
        except SkillValidationError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"success": True, "artifact": artifact}

    @router.delete("/artifacts/{artifact_id}")
    async def delete_artifact(
        artifact_id: str, user_id: str = "default"
    ) -> dict[str, object]:
        if not artifacts.delete_artifact(artifact_id, user_id):
            raise HTTPException(status_code=404, detail="作品不存在")
        return {"success": True, "artifact_id": artifact_id}

    @router.get("/speech/recent")
    async def recent_pet_speech(limit: int = 10) -> dict[str, object]:
        """Short display buffer for the drawer. Not long-term memory."""

        return {
            "success": True,
            "schema_version": PET_SPEECH_SCHEMA_VERSION,
            "kind": "recent_conversation",
            "items": speech.recent(max(0, min(limit, 50))),
        }

    @router.websocket("/events")
    async def stream_pet_events(
        websocket: WebSocket,
        user_id: str = "default",
    ) -> None:
        """Stream committed state and reaction events, including MCP writes."""

        if not user_id or len(user_id) > 128:
            await websocket.close(code=1008)
            return

        await websocket.accept()
        repository = pet_service.repository
        sequence = await asyncio.to_thread(
            repository.get_latest_event_sequence, user_id
        )
        speech_queue = speech.subscribe()
        await websocket.send_json(
            {
                "type": "pet_events_ready",
                "schema_version": PET_EVENT_SCHEMA_VERSION,
                "sequence": sequence,
            }
        )

        try:
            while True:
                events = await asyncio.to_thread(
                    repository.list_events_after,
                    sequence,
                    user_id,
                )
                for event in events:
                    for message in _messages_for_event(event, resolver):
                        await websocket.send_json(message)
                    sequence = event["sequence"]

                # Spoken sentences share this channel so the head bubble and
                # the status card stay in one ordered stream for the browser.
                while True:
                    try:
                        await websocket.send_json(speech_queue.get_nowait())
                    except asyncio.QueueEmpty:
                        break

                try:
                    await asyncio.wait_for(
                        websocket.receive_text(),
                        timeout=max(0.05, event_poll_interval),
                    )
                except asyncio.TimeoutError:
                    pass
        except WebSocketDisconnect:
            return
        finally:
            speech.unsubscribe(speech_queue)

    return router
