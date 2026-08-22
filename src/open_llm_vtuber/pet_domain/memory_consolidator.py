"""Agent-driven consolidation of fragmented long-term memories per category.

Runs an LLM pass over a memory category and merges fragmented/related entries
into a smaller set of richer entries. Merging keeps the first member as the
anchor (updated in place) and soft-deletes the absorbed duplicates, so the
audit trail and memory ids stay intact.

Triggered automatically after auto-extraction when a category grows crowded,
and exposed as an MCP tool so the agent can consolidate on demand.
"""

from __future__ import annotations

from typing import Any

from loguru import logger

from .memory_extractor import parse_extraction_json
from .memory_service import MEMORY_CATEGORIES, MemoryService, MemoryValidationError

CONSOLIDATION_MIN_SIZE = 6

CONSOLIDATION_PROMPT = """你是一名共同记忆整理员。下面是一类长期记忆（分类：{category}）。这些记忆可能零碎、重复或互相相关。

请把它们整理成更完整、更紧凑的条目：
- 把相似、相关或重复的条目合并为一条（例如多条关于颜色的偏好合并成一条完整的颜色偏好）
- 合并后的 summary 必须涵盖所有被合并条目的关键信息，不能丢失信息
- 每条输出必须包含 member_ids：该合并条目所包含的原始 memory_id 列表
- 没有可合并的条目就单独输出，member_ids 只包含它自己
- sensitive：被合并条目中任意一条是敏感内容，则必须为 true
- importance 取被合并条目中的最高值（1-5）
- 只返回 JSON 数组，不要输出任何其他文字

当前记忆列表：
{memories}

返回格式：[{{"member_ids": ["id1", "id2"], "title": "标题", "summary": "合并后的完整摘要", "importance": 3, "sensitive": false}}]
"""


def build_consolidation_messages(category: str, memories: list[dict[str, Any]]) -> str:
    """Render the memory list as a compact text block for the LLM."""
    lines = []
    for item in memories:
        privacy = item.get("privacy_level", "private")
        lines.append(
            f"- id: {item['memory_id']} | 标题: {item['title']} | 摘要: "
            f"{item['summary']} | 隐私: {privacy} | 重要度: {item.get('importance', 3)}"
        )
    return CONSOLIDATION_PROMPT.format(
        category=category, memories="\n".join(lines)
    )


def _clean_cluster(
    cluster: dict[str, Any], valid_ids: set[str]
) -> dict[str, Any] | None:
    member_ids = [
        str(item)
        for item in (cluster.get("member_ids") or [])
        if str(item) in valid_ids
    ]
    title = str(cluster.get("title") or "").strip()
    summary = str(cluster.get("summary") or "").strip()
    if not member_ids or not title or not summary:
        return None
    return {
        "member_ids": member_ids,
        "title": title[:80],
        "summary": summary[:500],
        "importance": cluster.get("importance", 3),
        "sensitive": bool(cluster.get("sensitive", False)),
    }


def apply_consolidation(
    memory_service: MemoryService,
    user_id: str,
    memories: list[dict[str, Any]],
    clusters: list[dict[str, Any]],
) -> int:
    """Apply merged clusters in place. Return the number of absorbed memories."""
    by_id = {item["memory_id"]: item for item in memories}
    valid_ids = set(by_id)
    processed: set[str] = set()
    absorbed = 0
    for cluster in clusters:
        cleaned = _clean_cluster(cluster, valid_ids)
        if cleaned is None:
            continue
        members = [by_id[mid] for mid in cleaned["member_ids"] if mid not in processed]
        if not members:
            continue
        anchor = members[0]
        others = members[1:]
        merged_sensitive = cleaned["sensitive"] or any(
            member["privacy_level"] == "sensitive" for member in members
        )
        try:
            memory_service.update_memory(
                anchor["memory_id"],
                user_id,
                title=cleaned["title"],
                summary=cleaned["summary"],
                importance=max(
                    cleaned["importance"],
                    *(member["importance"] for member in members),
                ),
                privacy_level="sensitive" if merged_sensitive else "private",
            )
        except MemoryValidationError as exc:
            logger.warning(f"记忆整理：合并主条目失败（{exc}）")
            continue
        processed.update(mid for mid in cleaned["member_ids"] if mid in by_id)
        for other in others:
            memory_service.delete_memory(other["memory_id"], user_id)
            processed.add(other["memory_id"])
            absorbed += 1
    return absorbed


async def consolidate_category(
    llm: Any,
    memory_service: MemoryService,
    user_id: str,
    category: str,
) -> int:
    """Run one consolidation pass over a category. Return absorbed count."""
    if category not in MEMORY_CATEGORIES:
        raise MemoryValidationError("未知记忆类别")
    memories = memory_service.list_memories(user_id, category=category, limit=100)
    if len(memories) < CONSOLIDATION_MIN_SIZE:
        return 0
    from .memory_extractor import collect_llm_text

    prompt = build_consolidation_messages(category, memories)
    try:
        text = await collect_llm_text(
            llm, [{"role": "user", "content": prompt}], ""
        )
    except Exception as exc:
        logger.warning(f"记忆整理：LLM 调用失败（{exc}）")
        return 0
    clusters = parse_extraction_json(text)
    if not clusters:
        logger.info(f"记忆整理：{category} 无整理结果")
        return 0
    absorbed = apply_consolidation(memory_service, user_id, memories, clusters)
    if absorbed:
        logger.info(f"记忆整理：{category} 合并掉 {absorbed} 条零碎记忆")
    return absorbed