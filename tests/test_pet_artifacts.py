"""Safe Skill contracts, real local artifacts and honest degradation."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from open_llm_vtuber.pet_domain import (
    ArtifactService,
    PetStateRepository,
    PetStateService,
    SkillValidationError,
)

try:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    FASTAPI_AVAILABLE = True
except ImportError:
    FASTAPI_AVAILABLE = False


class ArtifactTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.repository = PetStateRepository(root / "pet.db")
        self.state = PetStateService(self.repository)
        self.service = ArtifactService(self.repository, self.state, root / "artifacts")

    def test_writing_creates_real_markdown_and_index(self) -> None:
        result = self.service.create_writing(
            kind="letter",
            topic="继续努力的你",
            tone="温暖",
            max_length=500,
            request_id="write-1",
            user_id="owner",
        )

        artifact = result["artifact"]
        target = self.service.resolve_artifact_path(artifact)
        self.assertTrue(result["success"])
        self.assertTrue(target.is_file())
        self.assertEqual(target.suffix, ".md")
        self.assertIn("继续努力", target.read_text(encoding="utf-8"))
        self.assertEqual(len(self.service.list_artifacts("owner")), 1)
        self.assertGreater(
            self.state.get_pet_growth("owner").skill_mastery["writing"], 0
        )

    def test_same_request_is_idempotent(self) -> None:
        first = self.service.create_writing(
            kind="poem", topic="月光", request_id="same", user_id="owner"
        )
        second = self.service.create_writing(
            kind="poem", topic="月光", request_id="same", user_id="owner"
        )

        self.assertEqual(first["artifact_ids"], second["artifact_ids"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(len(self.service.list_artifacts("owner")), 1)

    def test_rhythm_is_honestly_labelled_and_playable_by_metadata(self) -> None:
        result = self.service.create_rhythmic_performance(
            topic="闪光", mood="明亮", request_id="rhythm", user_id="owner"
        )

        self.assertEqual(result["degraded_mode"], "rhythmic_performance")
        self.assertEqual(result["artifact"]["metadata"]["mode"], "rhythmic_performance")
        self.assertTrue(result["artifact"]["metadata"]["original_lyrics"])
        self.assertGreater(len(result["artifact"]["metadata"]["notes_hz"]), 3)

    def test_drawing_unavailable_creates_no_fake_file(self) -> None:
        before = list(self.service.artifact_root.rglob("*"))
        result = self.service.drawing_unavailable("draw-1")
        after = list(self.service.artifact_root.rglob("*"))

        self.assertFalse(result["success"])
        self.assertEqual(result["error_code"], "provider_unavailable")
        self.assertEqual(before, after)

    def test_invalid_kind_and_control_characters_are_rejected(self) -> None:
        with self.assertRaises(SkillValidationError):
            self.service.create_writing(
                kind="shell", topic="test", request_id="bad-kind"
            )
        with self.assertRaises(SkillValidationError):
            self.service.create_writing(
                kind="story", topic="bad\x00topic", request_id="bad-char"
            )

    def test_user_text_never_controls_the_output_path(self) -> None:
        result = self.service.create_writing(
            kind="story", topic="../../outside", request_id="path", user_id="owner"
        )
        target = self.service.resolve_artifact_path(result["artifact"])

        self.assertIn(self.service.artifact_root, target.parents)
        self.assertNotIn("outside", target.name)

    def test_delete_removes_both_index_visibility_and_file(self) -> None:
        result = self.service.create_writing(
            kind="diary", topic="今天", request_id="delete", user_id="owner"
        )
        artifact = result["artifact"]
        target = self.service.resolve_artifact_path(artifact)

        self.assertTrue(self.service.delete_artifact(artifact["artifact_id"], "owner"))
        self.assertFalse(target.exists())
        self.assertEqual(self.service.list_artifacts("owner"), [])

    def test_artifact_can_be_renamed_without_moving_outside_private_root(self) -> None:
        result = self.service.create_writing(
            kind="story", topic="星光", request_id="rename", user_id="owner"
        )
        original = result["artifact"]
        original_path = self.service.resolve_artifact_path(original)

        renamed = self.service.rename_artifact(
            original["artifact_id"], "我和小光的星光故事", "owner"
        )

        self.assertEqual(renamed["title"], "我和小光的星光故事")
        self.assertEqual(self.service.resolve_artifact_path(renamed), original_path)
        self.assertTrue(original_path.is_file())


@unittest.skipUnless(FASTAPI_AVAILABLE, "FastAPI is required for route tests")
class ArtifactRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        from open_llm_vtuber.pet_routes import init_pet_routes

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        repository = PetStateRepository(Path(self.temp.name) / "pet.db")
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
                service=PetStateService(repository),
                event_poll_interval=0.01,
            )
        )
        self.client = TestClient(app)

    def test_skill_capabilities_and_writing_route(self) -> None:
        skills = self.client.get("/api/pet/skills").json()["items"]
        drawing = next(item for item in skills if item["skill_id"] == "create_drawing")
        self.assertEqual(drawing["availability"], "unavailable")

        result = self.client.post(
            "/api/pet/skills/writing",
            json={
                "user_id": "owner",
                "kind": "letter",
                "topic": "明天",
                "request_id": "route-writing",
            },
        ).json()
        self.assertTrue(result["success"])
        artifact_id = result["artifact_ids"][0]
        content = self.client.get(
            f"/api/pet/artifacts/{artifact_id}/content?user_id=owner"
        )
        self.assertEqual(content.status_code, 200)
        self.assertIn("明天", content.text)

        renamed = self.client.patch(
            f"/api/pet/artifacts/{artifact_id}",
            json={"user_id": "owner", "title": "给明天的信"},
        )
        self.assertEqual(renamed.status_code, 200)
        self.assertEqual(renamed.json()["artifact"]["title"], "给明天的信")

        removed = self.client.delete(
            f"/api/pet/artifacts/{artifact_id}?user_id=owner"
        )
        self.assertEqual(removed.status_code, 200)
        self.assertEqual(
            self.client.get("/api/pet/artifacts?user_id=owner").json()["items"], []
        )

    def test_created_artifact_reaches_event_stream_without_a_path(self) -> None:
        with self.client.websocket_connect("/api/pet/events?user_id=owner") as events:
            events.receive_json()
            result = self.client.post(
                "/api/pet/skills/writing",
                json={
                    "user_id": "owner",
                    "kind": "poem",
                    "topic": "晨光",
                    "request_id": "event-writing",
                },
            ).json()
            event = events.receive_json()

        self.assertEqual(event["type"], "pet_artifact_created")
        self.assertEqual(event["artifact_id"], result["artifact_ids"][0])
        self.assertNotIn("relative_path", event)


if __name__ == "__main__":
    unittest.main()
