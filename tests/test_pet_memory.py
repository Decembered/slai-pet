"""Persistent, user-controlled memory candidates, recall and privacy guards."""

from __future__ import annotations

import json
import sqlite3
import unittest
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from open_llm_vtuber.pet_domain import (
    MemoryService,
    MemoryValidationError,
    PetStateRepository,
    PetStateService,
)

try:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    FASTAPI_AVAILABLE = True
except ImportError:
    FASTAPI_AVAILABLE = False


class MemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path.cwd() / "tmp" / "tests"
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / f"memory-{uuid4()}.db"
        self.addCleanup(self.path.unlink, missing_ok=True)
        self.repository = PetStateRepository(self.path)
        self.service = MemoryService(self.repository)

    def candidate(self, **overrides):
        values = {
            "user_id": "owner",
            "category": "preference",
            "title": "喜欢的颜色",
            "summary": "主人喜欢蓝色。",
            "tags": ["颜色", "蓝色"],
        }
        values.update(overrides)
        return self.service.save_candidate(**values)

    def test_candidate_requires_confirmation_before_recall(self) -> None:
        candidate = self.candidate()

        self.assertEqual(self.service.recall("蓝色", "owner"), [])
        memory = self.service.confirm_candidate(candidate["candidate_id"], "owner")

        recalled = self.service.recall("蓝色", "owner")
        self.assertEqual(recalled[0]["memory_id"], memory["memory_id"])
        self.assertEqual(recalled[0]["source_type"], "user_statement")

    def test_confirmed_memory_survives_a_new_service_instance(self) -> None:
        candidate = self.candidate()
        self.service.confirm_candidate(candidate["candidate_id"], "owner")

        fresh = MemoryService(PetStateRepository(self.path))

        self.assertEqual(len(fresh.list_memories("owner")), 1)

    def test_repeated_topic_merges_instead_of_duplicating(self) -> None:
        first = self.service.create_memory(
            user_id="owner",
            category="preference",
            title="喜欢的颜色",
            summary="喜欢蓝色。",
        )
        second = self.service.create_memory(
            user_id="owner",
            category="preference",
            title="喜欢 的 颜色",
            summary="最喜欢深蓝色。",
        )

        self.assertEqual(first["memory_id"], second["memory_id"])
        self.assertFalse(second["created"])
        self.assertEqual(
            self.service.list_memories("owner")[0]["summary"], "最喜欢深蓝色。"
        )

    def test_deleted_memory_disappears_from_search_and_recall(self) -> None:
        memory = self.service.create_memory(
            user_id="owner",
            category="preference",
            title="饮料",
            summary="喜欢热可可。",
        )
        self.service.delete_memory(memory["memory_id"], "owner")

        self.assertEqual(self.service.list_memories("owner", query="可可"), [])
        self.assertEqual(self.service.recall("可可", "owner"), [])

    def test_recall_is_bounded_to_eight_compact_records(self) -> None:
        for index in range(12):
            self.service.create_memory(
                user_id="owner",
                category="shared_experience",
                title=f"散步{index}",
                summary=f"一起去公园散步{index}。",
            )

        recalled = self.service.recall("散步", "owner", limit=99)

        self.assertEqual(len(recalled), 8)
        self.assertNotIn("privacy_level", recalled[0])

    def test_sensitive_candidate_is_marked_and_not_auto_saved(self) -> None:
        candidate = self.candidate(
            category="user_profile",
            title="健康信息",
            summary="主人明确提供了一条健康背景。",
            sensitive=True,
        )

        self.assertTrue(candidate["sensitive"])
        self.assertEqual(candidate["privacy_level"], "sensitive")
        self.assertEqual(self.service.list_memories("owner"), [])

    def test_images_credentials_and_base64_are_rejected(self) -> None:
        for unsafe in (
            "data:image/png;base64,AAAA",
            "API_KEY=secret",
            "Bearer abcdefghijklmnop",
        ):
            with self.subTest(unsafe=unsafe), self.assertRaises(MemoryValidationError):
                self.candidate(summary=unsafe)

    def test_audit_contains_no_private_summary(self) -> None:
        memory = self.service.create_memory(
            user_id="owner",
            category="preference",
            title="私密偏好",
            summary="这段文字不应进入审计。",
        )
        self.service.update_memory(memory["memory_id"], "owner", pinned=True)

        with sqlite3.connect(self.path) as connection:
            payloads = [
                row[0]
                for row in connection.execute(
                    "SELECT metadata_json FROM pet_memory_audit"
                )
            ]

        serialised = json.dumps(payloads, ensure_ascii=False)
        self.assertNotIn("这段文字", serialised)
        self.assertNotIn("私密偏好", serialised)


@unittest.skipUnless(FASTAPI_AVAILABLE, "FastAPI is required for route tests")
class MemoryRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        from open_llm_vtuber.pet_routes import init_pet_routes

        root = Path.cwd() / "tmp" / "tests"
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / f"memory-route-{uuid4()}.db"
        self.addCleanup(self.path.unlink, missing_ok=True)
        character = SimpleNamespace(
            character_name="小光",
            conf_name="SLAI Pet · 小太阳",
            live2d_model_name="mao_pro",
            tts_config=SimpleNamespace(
                tts_model="edge_tts", edge_tts=SimpleNamespace(voice="test")
            ),
        )
        app = FastAPI()
        app.include_router(
            init_pet_routes(
                SimpleNamespace(character_config=character),
                service=PetStateService(PetStateRepository(self.path)),
                event_poll_interval=0.01,
            )
        )
        self.client = TestClient(app)

    def test_candidate_confirm_edit_pin_and_delete_flow(self) -> None:
        candidate = self.client.post(
            "/api/pet/memory-candidates",
            json={
                "user_id": "owner",
                "category": "preference",
                "title": "颜色",
                "summary": "喜欢蓝色。",
            },
        ).json()["candidate"]
        memory = self.client.post(
            f"/api/pet/memory-candidates/{candidate['candidate_id']}/confirm?user_id=owner"
        ).json()["memory"]
        updated = self.client.patch(
            f"/api/pet/memories/{memory['memory_id']}",
            json={
                "user_id": "owner",
                "summary": "最喜欢深蓝色。",
                "pinned": True,
            },
        ).json()["memory"]

        self.assertEqual(updated["summary"], "最喜欢深蓝色。")
        self.assertTrue(updated["pinned"])
        self.assertEqual(
            self.client.get("/api/pet/memories?user_id=owner").json()["total"], 1
        )
        self.client.delete(f"/api/pet/memories/{memory['memory_id']}?user_id=owner")
        self.assertEqual(
            self.client.get("/api/pet/memories?user_id=owner").json()["total"], 0
        )

    def test_candidate_event_contains_no_private_summary(self) -> None:
        with self.client.websocket_connect("/api/pet/events?user_id=owner") as events:
            events.receive_json()
            self.client.post(
                "/api/pet/memory-candidates",
                json={
                    "user_id": "owner",
                    "category": "preference",
                    "title": "私密标题",
                    "summary": "绝不能进入事件的私密摘要。",
                },
            )
            event = events.receive_json()

        self.assertEqual(event["type"], "pet_memory_candidate_created")
        encoded = json.dumps(event, ensure_ascii=False)
        self.assertNotIn("私密标题", encoded)
        self.assertNotIn("私密摘要", encoded)


if __name__ == "__main__":
    unittest.main()
