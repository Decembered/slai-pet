"""Static browser-extension contract checks for requirements 3.0."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class FrontendContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.script = (ROOT / "frontend" / "pet-status.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "frontend" / "pet-status.css").read_text(encoding="utf-8")

    def test_satiety_is_rendered_as_one_hundred_minus_hunger(self) -> None:
        self.assertIn('hunger: "饱腹"', self.script)
        self.assertIn('key === "hunger" ? 100 - raw : raw', self.script)
        self.assertIn('key === "hunger" ? "饱腹"', self.script)

    def test_custom_camera_mirror_is_completely_absent(self) -> None:
        combined = self.script + self.styles
        self.assertNotIn("slai-pet-camera-pip", combined)
        self.assertNotIn("slai-pet-pip-video", combined)
        self.assertNotIn("CAMERA_STATE_KEY", combined)
        self.assertNotIn("findCameraStream", combined)

    def test_bubble_uses_priority_queue_semantic_pages_and_live_following(self) -> None:
        self.assertIn("bubbleQueue.sort", self.script)
        self.assertIn("semanticPages", self.script)
        self.assertIn("requestAnimationFrame(tick)", self.script)
        self.assertIn('variant: "reaction", priority: 3', self.script)
        self.assertIn('bubble_type === "proactive" ? 2 : 1', self.script)

    def test_reduced_motion_keeps_feedback_without_large_motion(self) -> None:
        self.assertIn("prefers-reduced-motion: reduce", self.styles)
        self.assertIn("reducedMotion ? 3 : count", self.script)
        self.assertIn("slai-pet-stage-effects.is-active", self.styles)

    def test_memory_life_and_artifact_centres_are_real_api_consumers(self) -> None:
        for endpoint in (
            "/api/pet/memories",
            "/api/pet/memory-candidates",
            "/api/pet/artifacts",
            "/api/pet/skills",
        ):
            self.assertIn(endpoint, self.script)
        self.assertIn('dataset.field = "today-plan"', self.script)
        self.assertIn('dataset.field = "social-bonds"', self.script)


if __name__ == "__main__":
    unittest.main()
