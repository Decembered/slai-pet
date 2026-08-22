"""Memory consolidation merges fragmented entries; organized recall groups by category."""

from __future__ import annotations

import asyncio
import unittest
from pathlib import Path
from uuid import uuid4

from open_llm_vtuber.pet_domain import MemoryService, MemoryValidationError, PetStateRepository
from open_llm_vtuber.pet_domain.memory_consolidator import (
    CONSOLIDATION_MIN_SIZE,
    apply_consolidation,
    consolidate_category,
)


class FakeLLM:
    def __init__(self, text: str = "") -> None:
        self.text = text

    async def chat_completion(self, messages, system=None, tools=None):
        for chunk in [self.text[i : i + 16] for i in range(0, len(self.text), 16)]:
            yield chunk


class ConsolidationTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path.cwd() / "tmp" / "tests"
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / f"consolidate-{uuid4()}.db"
        self.addCleanup(self.path.unlink, missing_ok=True)
        self.service = MemoryService(PetStateRepository(self.path))

    def preference(self, title: str, summary: str) -> dict:
        return self.service.create_memory(
            user_id="owner", category="preference", title=title, summary=summary
        )

    def test_apply_consolidation_merges_and_soft_deletes(self) -> None:
        first = self.preference("喜欢蓝色", "主人喜欢蓝色。")
        second = self.preference("喜欢深蓝", "主人最近喜欢深蓝色。")
        plan = [
            {
                "member_ids": [first["memory_id"], second["memory_id"]],
                "title": "颜色偏好",
                "summary": "主人喜欢蓝色，最近更偏爱深蓝色。",
                "importance": 4,
                "sensitive": False,
            }
        ]

        absorbed = apply_consolidation(self.service, "owner", self.service.list_memories("owner"), plan)

        self.assertEqual(absorbed, 1)
        memories = self.service.list_memories("owner")
        self.assertEqual(len(memories), 1)
        self.assertEqual(memories[0]["memory_id"], first["memory_id"])
        self.assertEqual(memories[0]["title"], "颜色偏好")
        self.assertEqual(memories[0]["importance"], 4)

    def test_apply_consolidation_keeps_sensitive_if_any_member(self) -> None:
        first = self.preference("牛奶", "主人喝牛奶。")
        second = self.service.create_memory(
            user_id="owner",
            category="preference",
            title="过敏",
            summary="主人对花生过敏。",
            privacy_level="sensitive",
        )
        plan = [
            {
                "member_ids": [first["memory_id"], second["memory_id"]],
                "title": "饮食偏好",
                "summary": "主人喝牛奶，对花生过敏。",
                "importance": 5,
                "sensitive": False,
            }
        ]

        apply_consolidation(self.service, "owner", self.service.list_memories("owner"), plan)

        kept = self.service.list_memories("owner")[0]
        self.assertEqual(kept["privacy_level"], "sensitive")

    def test_apply_consolidation_ignores_unknown_ids(self) -> None:
        one = self.preference("咖啡", "主人喝拿铁。")
        plan = [
            {
                "member_ids": [one["memory_id"], "no-such-id"],
                "title": "饮品",
                "summary": "主人只喝拿铁。",
                "importance": 3,
                "sensitive": False,
            }
        ]
        absorbed = apply_consolidation(self.service, "owner", self.service.list_memories("owner"), plan)
        self.assertEqual(absorbed, 0)

    def test_consolidate_skips_small_category(self) -> None:
        self.preference("a", "a")
        self.preference("b", "b")
        saved = asyncio.run(
            consolidate_category(FakeLLM("[]"), self.service, "owner", "preference")
        )
        self.assertEqual(saved, 0)

    def test_consolidate_end_to_end_with_llm(self) -> None:
        items = [
            self.preference(f"习惯{i}", f"主人的习惯{i}。")
            for i in range(CONSOLIDATION_MIN_SIZE)
        ]
        first, second = items[0], items[1]
        llm = FakeLLM(
            f'[{{"member_ids": ["{first["memory_id"]}", "{second["memory_id"]}"], '
            f'"title": "习惯合集", "summary": "主人的习惯0和习惯1。", "importance": 3, "sensitive": false}}]'
        )

        absorbed = asyncio.run(
            consolidate_category(llm, self.service, "owner", "preference")
        )

        self.assertEqual(absorbed, 1)
        memories = self.service.list_memories("owner")
        self.assertEqual(len(memories), CONSOLIDATION_MIN_SIZE - 1)


class OrganizedRecallTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path.cwd() / "tmp" / "tests"
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / f"recall-{uuid4()}.db"
        self.addCleanup(self.path.unlink, missing_ok=True)
        self.service = MemoryService(PetStateRepository(self.path))

    def test_recall_organized_groups_by_category(self) -> None:
        self.service.create_memory(
            user_id="owner", category="preference", title="颜色", summary="喜欢蓝色"
        )
        self.service.create_memory(
            user_id="owner", category="user_profile", title="职业", summary="程序员"
        )

        organized = self.service.recall_organized(user_id="owner")

        self.assertIn("preference", organized)
        self.assertIn("user_profile", organized)
        self.assertEqual(organized["preference"][0]["title"], "颜色")
        self.assertEqual(organized["user_profile"][0]["title"], "职业")

    def test_recall_caps_limit_at_eight(self) -> None:
        for i in range(10):
            self.service.create_memory(
                user_id="owner", category="preference", title=f"项{i}", summary=f"摘要{i}"
            )
        recalled = self.service.recall("项", "owner", limit=20)
        self.assertLessEqual(len(recalled), 8)

    def test_recall_unknown_category_raises(self) -> None:
        with self.assertRaises(MemoryValidationError):
            self.service.recall("x", "owner", category="nope")


if __name__ == "__main__":
    unittest.main()