"""Automatic long-term memory extraction: parsing, saving and dedup."""

from __future__ import annotations

import asyncio
import unittest
from pathlib import Path
from uuid import uuid4

from open_llm_vtuber.pet_domain import MemoryService, PetStateRepository
from open_llm_vtuber.pet_domain.memory_extractor import (
    build_extraction_messages,
    collect_llm_text,
    extract_and_save,
    parse_extraction_json,
    save_extracted_memories,
)


class FakeLLM:
    """Minimal stateless-LLM lookalike yielding the configured text chunks."""

    def __init__(self, text: str = "") -> None:
        self.text = text
        self.calls: list[tuple] = []

    async def chat_completion(self, messages, system=None, tools=None):
        self.calls.append((messages, system, tools))
        for chunk in [self.text[i : i + 16] for i in range(0, len(self.text), 16)]:
            yield chunk


class FailingLLM:
    async def chat_completion(self, messages, system=None, tools=None):
        raise RuntimeError("api down")
        yield  # pragma: no cover


class MemoryExtractorTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path.cwd() / "tmp" / "tests"
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / f"extractor-{uuid4()}.db"
        self.addCleanup(self.path.unlink, missing_ok=True)
        self.service = MemoryService(PetStateRepository(self.path))

    def test_build_messages_maps_roles_and_skips_noise(self) -> None:
        history = [
            {"role": "human", "content": "我喜欢蓝色"},
            {"role": "ai", "content": "好的"},
            {"role": "system", "content": "meta"},
            {"role": "human", "content": "[Interrupted by user]"},
        ]
        messages = build_extraction_messages(history)
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[0]["role"], "user")
        self.assertEqual(messages[1]["role"], "assistant")

    def test_build_messages_keeps_recent_window(self) -> None:
        history = [{"role": "human", "content": f"消息{i}"} for i in range(30)]
        messages = build_extraction_messages(history, limit=10)
        self.assertEqual(len(messages), 10)
        self.assertIn("消息29", messages[-1]["content"])

    def test_parse_json_array_and_fence(self) -> None:
        raw = '```json\n[{"category": "preference", "title": "颜色", "summary": "喜欢蓝色"}]\n```'
        items = parse_extraction_json(raw)
        self.assertEqual(items[0]["title"], "颜色")

    def test_parse_garbage_returns_empty(self) -> None:
        self.assertEqual(parse_extraction_json(""), [])
        self.assertEqual(parse_extraction_json("不是 JSON"), [])
        self.assertEqual(parse_extraction_json('{"a": 1}'), [])

    def test_save_skips_invalid_and_counts(self) -> None:
        items = [
            {"category": "preference", "title": "颜色", "summary": "喜欢蓝色"},
            {"category": "nope", "title": "x", "summary": "y"},
            {"category": "preference", "title": "", "summary": "缺标题"},
        ]
        saved = save_extracted_memories(self.service, items, "owner")
        self.assertEqual(saved, 1)
        memories = self.service.list_memories("owner")
        self.assertEqual(len(memories), 1)
        self.assertEqual(memories[0]["source_type"], "auto_extract")

    def test_sensitive_item_gets_sensitive_privacy(self) -> None:
        items = [
            {
                "category": "user_profile",
                "title": "健康状况",
                "summary": "主人对花生过敏",
                "sensitive": True,
            }
        ]
        save_extracted_memories(self.service, items, "owner")
        memory = self.service.list_memories("owner")[0]
        self.assertEqual(memory["privacy_level"], "sensitive")

    def test_repeated_topic_merges(self) -> None:
        first = [{"category": "preference", "title": "颜色", "summary": "喜欢蓝色"}]
        second = [{"category": "preference", "title": "颜色", "summary": "最喜欢深蓝"}]
        save_extracted_memories(self.service, first, "owner")
        save_extracted_memories(self.service, second, "owner")
        memories = self.service.list_memories("owner")
        self.assertEqual(len(memories), 1)
        self.assertIn("深蓝", memories[0]["summary"])

    def test_extract_and_save_end_to_end(self) -> None:
        llm = FakeLLM('[{"category": "preference", "title": "颜色", "summary": "主人喜欢蓝色"}]')
        history = [
            {"role": "human", "content": "我喜欢蓝色"},
            {"role": "ai", "content": "记住了"},
        ]
        saved = asyncio.run(extract_and_save(llm, self.service, history, "owner"))
        self.assertEqual(saved, 1)
        self.assertEqual(len(llm.calls), 1)

    def test_extract_skips_short_window(self) -> None:
        llm = FakeLLM('[{"category": "preference", "title": "x", "summary": "y"}]')
        saved = asyncio.run(
            extract_and_save(llm, self.service, [{"role": "human", "content": "hi"}], "owner")
        )
        self.assertEqual(saved, 0)
        self.assertEqual(llm.calls, [])

    def test_extract_returns_zero_on_llm_failure(self) -> None:
        history = [
            {"role": "human", "content": "我喜欢蓝色"},
            {"role": "ai", "content": "记住了"},
        ]
        saved = asyncio.run(extract_and_save(FailingLLM(), self.service, history, "owner"))
        self.assertEqual(saved, 0)

    def test_collect_llm_text_concatenates(self) -> None:
        llm = FakeLLM("一二三四五六七八九十")
        text = asyncio.run(collect_llm_text(llm, [{"role": "user", "content": "x"}], "sys"))
        self.assertEqual(text, "一二三四五六七八九十")


if __name__ == "__main__":
    unittest.main()