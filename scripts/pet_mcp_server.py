"""Local MCP server exposing the first safe SLAI Pet business tools."""

from __future__ import annotations

import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from open_llm_vtuber.pet_domain import (
    ArtifactService,
    MemoryService,
    PetStateRepository,
    PetStateService,
)

DATABASE_PATH = os.getenv("SLAI_PET_DB_PATH", "data/pet.db")
repository = PetStateRepository(DATABASE_PATH)
service = PetStateService(repository)
memory_service = MemoryService(repository)
artifact_service = ArtifactService(
    repository, service, Path(DATABASE_PATH).parent / "artifacts"
)
mcp = FastMCP("slai-pet-state")


@mcp.tool()
def get_pet_state(user_id: str = "default") -> dict:
    """Get the pet's real persisted state before discussing its condition."""

    return {
        "success": True,
        "state": service.get_pet_state(user_id).to_dict(),
        "growth": service.get_pet_growth(user_id).to_dict(),
    }


@mcp.tool()
def feed_pet(
    food: str = "小鱼干",
    user_id: str = "default",
    request_id: str | None = None,
) -> dict:
    """Feed the pet once and persist state changes; safe to retry with request_id."""

    return service.feed_pet(
        user_id=user_id,
        food=food,
        request_id=request_id,
    ).to_dict()


@mcp.tool()
def play_with_pet(
    game: str = "追激光笔",
    user_id: str = "default",
    request_id: str | None = None,
) -> dict:
    """Play with the pet once: spends energy, raises mood and intimacy."""

    return service.play_with_pet(
        user_id=user_id,
        game=game,
        request_id=request_id,
    ).to_dict()


@mcp.tool()
def clean_pet(
    method: str = "洗澡",
    user_id: str = "default",
    request_id: str | None = None,
) -> dict:
    """Clean the pet once: raises cleanliness and slightly improves mood."""

    return service.clean_pet(
        user_id=user_id,
        method=method,
        request_id=request_id,
    ).to_dict()


@mcp.tool()
def put_pet_to_sleep(
    user_id: str = "default",
    request_id: str | None = None,
) -> dict:
    """Put the pet to sleep so energy recovers over real elapsed time."""

    return service.put_pet_to_sleep(
        user_id=user_id,
        request_id=request_id,
    ).to_dict()


@mcp.tool()
def save_memory_candidate(
    category: str,
    title: str,
    summary: str,
    user_id: str = "default",
    privacy_level: str = "private",
    sensitive: bool = False,
) -> dict:
    """Save a structured memory candidate for the user to confirm in the UI."""

    return {
        "success": True,
        "candidate": memory_service.save_candidate(
            user_id=user_id,
            category=category,
            title=title,
            summary=summary,
            privacy_level=privacy_level,
            sensitive=sensitive,
        ),
        "requires_confirmation": True,
    }


@mcp.tool()
def save_memory(
    category: str,
    title: str,
    summary: str,
    user_id: str = "default",
    privacy_level: str = "private",
    sensitive: bool = False,
) -> dict:
    """Save one memory permanently right away when the owner explicitly asks to be remembered."""

    return {
        "success": True,
        "memory": memory_service.create_memory(
            user_id=user_id,
            category=category,
            title=title,
            summary=summary,
            source_type="user_request",
            privacy_level="sensitive" if sensitive else privacy_level,
        ),
    }


@mcp.tool()
def search_memories(
    query: str = "",
    category: str = "",
    user_id: str = "default",
    limit: int = 8,
) -> dict:
    """Retrieve shared memory. With no query and no category, returns the full digest grouped by
    category (use this to get a comprehensive picture of the owner). Optionally filter by category
    (user_profile/preference/shared_experience/promise_and_todo/pet_life/artifact). At most 8 per query."""

    if not query and not category:
        return {
            "success": True,
            "organized": memory_service.recall_organized(
                user_id=user_id, per_category=limit
            ),
        }
    return {
        "success": True,
        "items": memory_service.recall(
            query, user_id, limit, category=category or None
        ),
    }


@mcp.tool()
def consolidate_memories(
    category: str,
    plan: list[dict],
    user_id: str = "default",
) -> dict:
    """Apply an agent-generated merge plan to organise one memory category.
    plan items: [{"member_ids": [...], "title": ..., "summary": ..., "importance": n, "sensitive": bool}].
    The merged entry keeps the first member and absorbs the others."""

    from open_llm_vtuber.pet_domain.memory_consolidator import apply_consolidation

    memories = memory_service.list_memories(user_id, category=category, limit=100)
    absorbed = apply_consolidation(memory_service, user_id, memories, plan)
    return {"success": True, "category": category, "absorbed": absorbed}


@mcp.tool()
def get_memory_detail(memory_id: str, user_id: str = "default") -> dict:
    """Read one confirmed memory with its source and saved time."""

    return {"success": True, "memory": memory_service.get_memory(memory_id, user_id)}


@mcp.tool()
def create_writing(
    kind: str,
    topic: str,
    tone: str = "温暖",
    max_length: int = 500,
    user_id: str = "default",
    request_id: str | None = None,
) -> dict:
    """Create and index a real private Markdown writing artifact."""

    from uuid import uuid4

    return artifact_service.create_writing(
        kind=kind,
        topic=topic,
        tone=tone,
        max_length=max_length,
        user_id=user_id,
        request_id=request_id or str(uuid4()),
    )


@mcp.tool()
def create_drawing(
    prompt: str,
    style: str = "温暖插画",
    aspect_ratio: str = "1:1",
    request_id: str | None = None,
) -> dict:
    """Report drawing availability honestly; never create a placeholder image."""

    from uuid import uuid4

    _ = (prompt, style, aspect_ratio)
    return artifact_service.drawing_unavailable(request_id or str(uuid4()))


@mcp.tool()
def create_rhythmic_performance(
    topic: str,
    mood: str = "明亮",
    user_id: str = "default",
    request_id: str | None = None,
) -> dict:
    """Create an original rhythm-performance artifact, not professional singing."""

    from uuid import uuid4

    return artifact_service.create_rhythmic_performance(
        topic=topic,
        mood=mood,
        user_id=user_id,
        request_id=request_id or str(uuid4()),
    )


if __name__ == "__main__":
    mcp.run(transport="stdio")
