"""User-controlled long-term memory, separate from raw chat history."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from .repository import PetStateRepository

MEMORY_CATEGORIES = {
    "user_profile",
    "preference",
    "shared_experience",
    "promise_and_todo",
    "pet_life",
    "artifact",
}
PRIVACY_LEVELS = {"private", "shared", "sensitive"}
_FORBIDDEN = re.compile(
    r"(?:data:image|base64,|api[_ -]?key|bearer\s+[a-z0-9._-]+|sk-[a-z0-9_-]{12,})",
    re.IGNORECASE,
)
_SPACE = re.compile(r"\s+")


class MemoryValidationError(ValueError):
    """Raised when content is unsafe or outside the frozen memory contract."""


def _clean_text(value: str, *, maximum: int, field: str) -> str:
    text = _SPACE.sub(" ", str(value or "")).strip()
    if not text:
        raise MemoryValidationError(f"{field}不能为空")
    if len(text) > maximum:
        raise MemoryValidationError(f"{field}超过{maximum}字")
    if _FORBIDDEN.search(text):
        raise MemoryValidationError(f"{field}包含禁止写入记忆的数据")
    return text


def _normalise_title(value: str) -> str:
    return _SPACE.sub("", value).casefold()


class MemoryService:
    """Create candidates, confirm/merge memories, and perform bounded recall."""

    def __init__(self, repository: PetStateRepository) -> None:
        self.repository = repository

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def save_candidate(
        self,
        *,
        user_id: str = "default",
        category: str,
        title: str,
        summary: str,
        source_type: str = "user_statement",
        source_ids: list[str] | None = None,
        confidence: float = 1.0,
        importance: int = 3,
        privacy_level: str = "private",
        tags: list[str] | None = None,
        sensitive: bool = False,
    ) -> dict[str, Any]:
        if category not in MEMORY_CATEGORIES:
            raise MemoryValidationError("未知记忆类别")
        if privacy_level not in PRIVACY_LEVELS:
            raise MemoryValidationError("未知隐私级别")
        now = self._now()
        candidate = {
            "candidate_id": str(uuid4()),
            "user_id": _clean_text(user_id, maximum=128, field="user_id"),
            "category": category,
            "title": _clean_text(title, maximum=80, field="标题"),
            "summary": _clean_text(summary, maximum=500, field="摘要"),
            "source_type": _clean_text(source_type, maximum=64, field="来源"),
            "source_ids": [str(item)[:128] for item in (source_ids or [])[:10]],
            "confidence": max(0.0, min(1.0, float(confidence))),
            "importance": max(1, min(5, int(importance))),
            "privacy_level": "sensitive" if sensitive else privacy_level,
            "sensitive": bool(sensitive),
            "status": "pending",
            "created_at": now,
            "updated_at": now,
            "tags": [
                _clean_text(item, maximum=32, field="标签")
                for item in (tags or [])[:10]
            ],
        }
        self.repository.save_memory_candidate(candidate)
        self._event(
            user_id=candidate["user_id"],
            event_type="MemoryCandidateCreated",
            entity_id=candidate["candidate_id"],
            payload={"candidate_id": candidate["candidate_id"], "category": category},
        )
        return candidate

    def list_candidates(
        self, user_id: str = "default", status: str = "pending", limit: int = 50
    ) -> list[dict[str, Any]]:
        return self.repository.list_memory_candidates(user_id, status, limit)

    def confirm_candidate(
        self, candidate_id: str, user_id: str = "default"
    ) -> dict[str, Any]:
        candidate = self.repository.get_memory_candidate(candidate_id)
        if not candidate or candidate["user_id"] != user_id:
            raise MemoryValidationError("记忆候选不存在")
        if candidate["status"] != "pending":
            raise MemoryValidationError("记忆候选已经处理")
        result = self.create_memory(
            user_id=user_id,
            category=candidate["category"],
            title=candidate["title"],
            summary=candidate["summary"],
            source_type=candidate["source_type"],
            source_ids=[candidate_id, *candidate["source_ids"]],
            confidence=candidate["confidence"],
            importance=candidate["importance"],
            privacy_level=candidate["privacy_level"],
            tags=candidate["tags"],
        )
        self.repository.update_memory_candidate_status(
            candidate_id, "confirmed", self._now()
        )
        return result

    def reject_candidate(self, candidate_id: str, user_id: str = "default") -> None:
        candidate = self.repository.get_memory_candidate(candidate_id)
        if not candidate or candidate["user_id"] != user_id:
            raise MemoryValidationError("记忆候选不存在")
        self.repository.update_memory_candidate_status(
            candidate_id, "rejected", self._now()
        )

    def create_memory(
        self,
        *,
        user_id: str = "default",
        category: str,
        title: str,
        summary: str,
        source_type: str = "user_confirmed",
        source_ids: list[str] | None = None,
        confidence: float = 1.0,
        importance: int = 3,
        privacy_level: str = "private",
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        if category not in MEMORY_CATEGORIES:
            raise MemoryValidationError("未知记忆类别")
        if privacy_level not in PRIVACY_LEVELS:
            raise MemoryValidationError("未知隐私级别")
        title = _clean_text(title, maximum=80, field="标题")
        now = self._now()
        memory = {
            "memory_id": str(uuid4()),
            "user_id": _clean_text(user_id, maximum=128, field="user_id"),
            "category": category,
            "title": title,
            "normalized_title": _normalise_title(title),
            "summary": _clean_text(summary, maximum=500, field="摘要"),
            "source_type": _clean_text(source_type, maximum=64, field="来源"),
            "source_ids": [str(item)[:128] for item in (source_ids or [])[:10]],
            "confidence": max(0.0, min(1.0, float(confidence))),
            "importance": max(1, min(5, int(importance))),
            "privacy_level": privacy_level,
            "status": "active",
            "pinned": False,
            "created_at": now,
            "updated_at": now,
            "tags": [
                _clean_text(item, maximum=32, field="标签")
                for item in (tags or [])[:10]
            ],
        }
        saved, created = self.repository.upsert_memory(memory)
        self._audit(saved, "created" if created else "merged")
        self._event(
            user_id=saved["user_id"],
            event_type="PetMemoryCreated" if created else "PetMemoryUpdated",
            entity_id=saved["memory_id"],
            payload={"memory_id": saved["memory_id"], "category": saved["category"]},
        )
        return {**saved, "created": created}

    def list_memories(
        self,
        user_id: str = "default",
        *,
        query: str = "",
        category: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        if category and category not in MEMORY_CATEGORIES:
            raise MemoryValidationError("未知记忆类别")
        safe_query = _clean_text(query, maximum=80, field="搜索") if query else ""
        return self.repository.list_memories(
            user_id, query=safe_query, category=category, limit=limit
        )

    def get_memory(self, memory_id: str, user_id: str = "default") -> dict[str, Any]:
        memory = self.repository.get_memory(memory_id)
        if not memory or memory["user_id"] != user_id:
            raise MemoryValidationError("记忆不存在")
        return memory

    def update_memory(
        self, memory_id: str, user_id: str = "default", **changes: Any
    ) -> dict[str, Any]:
        current = self.get_memory(memory_id, user_id)
        fields: dict[str, Any] = {}
        if "title" in changes:
            fields["title"] = _clean_text(changes["title"], maximum=80, field="标题")
            fields["normalized_title"] = _normalise_title(fields["title"])
        if "summary" in changes:
            fields["summary"] = _clean_text(
                changes["summary"], maximum=500, field="摘要"
            )
        if "importance" in changes:
            fields["importance"] = max(1, min(5, int(changes["importance"])))
        if "privacy_level" in changes:
            if changes["privacy_level"] not in PRIVACY_LEVELS:
                raise MemoryValidationError("未知隐私级别")
            fields["privacy_level"] = changes["privacy_level"]
        if "pinned" in changes:
            fields["pinned"] = int(bool(changes["pinned"]))
        if "tags" in changes:
            fields["tags_json"] = json.dumps(
                [
                    _clean_text(item, maximum=32, field="标签")
                    for item in changes["tags"][:10]
                ],
                ensure_ascii=False,
            )
        updated = self.repository.update_memory(memory_id, fields, self._now())
        if updated is None:
            raise MemoryValidationError("记忆不存在")
        self._audit(current, "updated", fields=list(fields))
        self._event(
            user_id=current["user_id"],
            event_type="PetMemoryUpdated",
            entity_id=memory_id,
            payload={"memory_id": memory_id},
        )
        return updated

    def delete_memory(self, memory_id: str, user_id: str = "default") -> None:
        current = self.get_memory(memory_id, user_id)
        self.repository.update_memory(memory_id, {"status": "deleted"}, self._now())
        self._audit(current, "deleted")
        self._event(
            user_id=current["user_id"],
            event_type="PetMemoryDeleted",
            entity_id=memory_id,
            payload={"memory_id": memory_id},
        )

    def recall(
        self,
        query: str,
        user_id: str = "default",
        limit: int = 8,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return compact summaries and mark their explainable recall time."""

        if category and category not in MEMORY_CATEGORIES:
            raise MemoryValidationError("未知记忆类别")
        memories = self.list_memories(
            user_id, query=query, category=category, limit=max(1, min(int(limit), 8))
        )
        recalled_at = self._now()
        self.repository.mark_memory_recalled(
            [item["memory_id"] for item in memories], recalled_at
        )
        return [
            {
                "memory_id": item["memory_id"],
                "category": item["category"],
                "title": item["title"],
                "summary": item["summary"],
                "source_type": item["source_type"],
                "saved_at": item["created_at"],
                "confidence": item["confidence"],
                "pinned": item["pinned"],
            }
            for item in memories
        ]

    def recall_organized(
        self,
        user_id: str = "default",
        query: str = "",
        category: str | None = None,
        per_category: int = 5,
    ) -> dict[str, list[dict[str, Any]]]:
        """Recall grouped by category so the agent gets a comprehensive overview."""

        categories = (
            [category] if category in MEMORY_CATEGORIES else list(MEMORY_CATEGORIES)
        )
        organized: dict[str, list[dict[str, Any]]] = {}
        for cat in categories:
            items = self.list_memories(
                user_id, query=query, category=cat, limit=max(1, min(int(per_category), 8))
            )
            if not items:
                continue
            organized[cat] = [
                {
                    "memory_id": item["memory_id"],
                    "title": item["title"],
                    "summary": item["summary"],
                    "source_type": item["source_type"],
                    "saved_at": item["created_at"],
                    "confidence": item["confidence"],
                    "pinned": item["pinned"],
                }
                for item in items
            ]
        recalled_at = self._now()
        self.repository.mark_memory_recalled(
            [
                item["memory_id"]
                for items in organized.values()
                for item in items
            ],
            recalled_at,
        )
        return organized

    def _audit(self, memory: dict[str, Any], action: str, **metadata: Any) -> None:
        # Audit intentionally stores no title/summary/private source text.
        self.repository.audit_memory(
            str(uuid4()),
            memory["memory_id"],
            memory["user_id"],
            action,
            metadata,
            self._now(),
        )

    def _event(
        self,
        *,
        user_id: str,
        event_type: str,
        entity_id: str,
        payload: dict[str, Any],
    ) -> None:
        event_id = str(uuid4())
        self.repository.append_event(
            event_id=event_id,
            request_id=f"memory:{event_type}:{entity_id}:{event_id}",
            user_id=user_id,
            event_type=event_type,
            payload=payload,
            created_at=self._now(),
        )
