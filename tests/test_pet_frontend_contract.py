"""Static browser-extension contract checks for requirements 3.0."""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class FrontendContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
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

    def test_scene_first_interaction_contract_is_present(self) -> None:
        for token in (
            "slai-scene-conversation",
            "slai-upstream-chat-sidebar",
            "slai-pet-interaction-zone",
            "petTapChoices",
            "appendSceneMessage",
            "slai-scene-composer",
            "slai-scene-footer-controls",
            "syncSceneFooterControls",
            "data-scene-footer",
            "submitSceneMessage",
            "slai-scene-tools",
            "openSceneMediaPanel",
            "slai-upstream-scene-status",
            "slai-upstream-scene-subtitle",
        ):
            self.assertIn(token, self.script)
        self.assertIn("#root.slai-scene-root .slai-upstream-chat-sidebar", self.styles)
        self.assertIn("#slai-scene-composer", self.styles)
        self.assertIn(".slai-scene-footer-controls", self.styles)
        self.assertIn(".slai-scene-footer-button[data-state=\"muted\"]", self.styles)
        self.assertIn("#slai-scene-tools", self.styles)
        self.assertIn("#root.slai-scene-root .slai-upstream-scene-status", self.styles)
        self.assertIn("#root.slai-scene-root .slai-upstream-scene-subtitle", self.styles)
        self.assertIn("right: 24px", self.styles)
        self.assertIn("#slai-pet-interaction-zone:focus-visible", self.styles)
        self.assertIn("prefers-reduced-motion: reduce", self.styles)

    def test_runtime_endpoint_bootstrap_keeps_chat_and_events_on_same_origin(self) -> None:
        for token in (
            'id="slai-runtime-endpoint-bootstrap"',
            "window.location.origin",
            "storage = window.localStorage",
            'storage.getItem("wsUrl")',
            'storage.getItem("baseUrl")',
            "if (!storage) return",
            "/client-ws",
        ):
            self.assertIn(token, self.html)

    def test_runtime_endpoint_bootstrap_handles_storage_failures(self) -> None:
        bootstrap = self.html.split('<script id="slai-runtime-endpoint-bootstrap">', 1)[1]
        bootstrap = bootstrap.split("</script>", 1)[0]
        node_script = f"""
globalThis.window = {{
  location: {{ protocol: "http:", origin: "http://127.0.0.1:12394" }},
  localStorage: {{
    values: {{
      wsUrl: "ws://127.0.0.1:12393/client-ws",
      baseUrl: "http://127.0.0.1:12393"
    }},
    getItem(key) {{ return this.values[key] ?? null; }},
    setItem(key, value) {{ this.values[key] = value; }}
  }}
}};
eval({json.dumps(bootstrap)});
if (window.localStorage.values.wsUrl !== "ws://127.0.0.1:12394/client-ws") process.exit(1);
if (window.localStorage.values.baseUrl !== "http://127.0.0.1:12394") process.exit(1);
window.localStorage.values.wsUrl = "ws://custom.example/client-ws";
window.localStorage.values.baseUrl = "https://custom.example";
window.location.origin = "http://127.0.0.1:12395";
eval({json.dumps(bootstrap)});
if (window.localStorage.values.wsUrl !== "ws://custom.example/client-ws") process.exit(1);
if (window.localStorage.values.baseUrl !== "https://custom.example") process.exit(1);
Object.defineProperty(window, "localStorage", {{ get() {{ throw new Error("blocked"); }} }});
eval({json.dumps(bootstrap)});
"""
        result = subprocess.run(
            ["node", "-e", node_script],
            capture_output=True,
            check=False,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_scene_submit_waits_for_upstream_connection_before_proxying(self) -> None:
        for token in (
            "sceneMessagePending",
            "waitForUpstreamConnection",
            "MutationObserver",
            "await waitForUpstreamConnection()",
            "UPSTREAM_CONNECTED_LABELS",
            '"点击重新连接"',
            '"Connected"',
            'document.querySelector(".slai-scene-host") || document.body',
        ):
            self.assertIn(token, self.script)


if __name__ == "__main__":
    unittest.main()
