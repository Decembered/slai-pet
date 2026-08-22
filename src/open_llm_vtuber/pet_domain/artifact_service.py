"""Safe local Skills and a private, indexed artifact library."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from .repository import PetStateRepository
from .state_service import PetStateService

_SAFE_TEXT = re.compile(r"^[^\x00-\x08\x0b\x0c\x0e-\x1f]+$")
WRITING_KINDS = {"story", "poem", "diary", "letter", "memory_note"}


class SkillValidationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class SkillDefinition:
    skill_id: str
    display_name: str
    description: str
    input_schema: dict[str, Any]
    required_permissions: tuple[str, ...]
    availability: str
    unavailable_reason: str | None
    execution_mode: str
    timeout_seconds: int
    output_types: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["required_permissions"] = list(self.required_permissions)
        data["output_types"] = list(self.output_types)
        return data


class ArtifactService:
    """Create real local files without accepting any caller-controlled path."""

    def __init__(
        self,
        repository: PetStateRepository,
        state_service: PetStateService,
        artifact_root: Path | str = "data/artifacts",
    ) -> None:
        self.repository = repository
        self.state_service = state_service
        self.artifact_root = Path(artifact_root).resolve()
        self.artifact_root.mkdir(parents=True, exist_ok=True)

    @property
    def definitions(self) -> list[dict[str, Any]]:
        return [
            SkillDefinition(
                "create_writing",
                "小光写作",
                "创作本地私有的短故事、诗、日记或信件。",
                {"kind": sorted(WRITING_KINDS), "topic": "string", "tone": "string"},
                ("write_private_artifact",),
                "available",
                None,
                "local",
                10,
                ("text/markdown",),
            ).to_dict(),
            SkillDefinition(
                "create_drawing",
                "小光绘画",
                "通过配置的图像供应商生成图片。",
                {"prompt": "string", "style": "string", "aspect_ratio": "string"},
                ("external_image_provider", "write_private_artifact"),
                "unavailable",
                "尚未配置可用的图像生成供应商；不会用占位图冒充作品。",
                "external",
                60,
                ("image/png", "image/webp"),
            ).to_dict(),
            SkillDefinition(
                "rhythmic_performance",
                "节奏表演",
                "生成原创短歌词与可播放的 WebAudio 音符序列。",
                {"topic": "string", "mood": "string"},
                ("write_private_artifact", "browser_audio"),
                "available",
                None,
                "local_degraded",
                10,
                ("text/markdown", "application/json"),
            ).to_dict(),
        ]

    @staticmethod
    def _text(value: str, field: str, maximum: int) -> str:
        text = " ".join(str(value or "").split()).strip()
        if not text:
            raise SkillValidationError(f"{field}不能为空")
        if len(text) > maximum:
            raise SkillValidationError(f"{field}超过{maximum}字")
        if not _SAFE_TEXT.match(text) or "base64," in text.lower():
            raise SkillValidationError(f"{field}包含不安全内容")
        return text

    def create_writing(
        self,
        *,
        kind: str,
        topic: str,
        tone: str = "温暖",
        max_length: int = 500,
        request_id: str,
        user_id: str = "default",
        source_memory_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        if kind not in WRITING_KINDS:
            raise SkillValidationError("不支持的写作类型")
        existing = self.repository.get_artifact_by_request(request_id)
        if existing:
            return self._result(existing, duplicate=True)
        topic = self._text(topic, "主题", 160)
        tone = self._text(tone, "语气", 32)
        max_length = max(80, min(int(max_length), 1200))
        title, content = self._writing_template(kind, topic, tone)
        content = content[:max_length]
        artifact = self._write_markdown(
            request_id=request_id,
            user_id=user_id,
            skill_id="create_writing",
            artifact_type="writing",
            title=title,
            summary=content.replace("\n", " ")[:120],
            content=f"# {title}\n\n{content}\n",
            source_memory_ids=source_memory_ids or [],
            metadata={"kind": kind, "tone": tone, "generator": "local_template_v1"},
        )
        self.state_service.complete_skill(
            user_id=user_id,
            skill_id="writing",
            request_id=f"skill:{request_id}",
            base_experience=5,
            mastery_delta=4,
        )
        return self._result(artifact)

    def create_rhythmic_performance(
        self,
        *,
        topic: str,
        mood: str = "明亮",
        request_id: str,
        user_id: str = "default",
    ) -> dict[str, Any]:
        existing = self.repository.get_artifact_by_request(request_id)
        if existing:
            return self._result(
                existing, duplicate=True, degraded_mode="rhythmic_performance"
            )
        topic = self._text(topic, "主题", 80)
        mood = self._text(mood, "氛围", 32)
        title = f"《{topic}的闪光节拍》"
        lyrics = (
            f"围着{topic}转一圈，微光落在手心间；\n"
            "哒、哒、哒，今天的勇气多一点；\n"
            "不借谁的旧旋律，这是小光的新一天。"
        )
        notes = [523.25, 659.25, 783.99, 659.25, 880.0, 783.99]
        artifact = self._write_markdown(
            request_id=request_id,
            user_id=user_id,
            skill_id="rhythmic_performance",
            artifact_type="rhythmic_performance",
            title=title,
            summary=f"{mood}的原创节奏表演：{topic}",
            content=f"# {title}\n\n模式：节奏表演/哼唱（非专业歌声合成）\n\n{lyrics}\n",
            source_memory_ids=[],
            metadata={
                "mode": "rhythmic_performance",
                "mood": mood,
                "notes_hz": notes,
                "beat_ms": 260,
                "original_lyrics": True,
            },
        )
        self.state_service.complete_skill(
            user_id=user_id,
            skill_id="music",
            request_id=f"skill:{request_id}",
            base_experience=4,
            mastery_delta=3,
        )
        return self._result(artifact, degraded_mode="rhythmic_performance")

    def drawing_unavailable(self, request_id: str) -> dict[str, Any]:
        return {
            "success": False,
            "skill_id": "create_drawing",
            "request_id": request_id,
            "message": "绘画暂不可用：尚未配置图像生成供应商，我不会用占位图冒充完成。",
            "artifact_ids": [],
            "error_code": "provider_unavailable",
            "degraded_mode": None,
        }

    def list_artifacts(
        self, user_id: str = "default", limit: int = 20
    ) -> list[dict[str, Any]]:
        return self.repository.list_artifacts(user_id, limit)

    def get_artifact(
        self, artifact_id: str, user_id: str = "default"
    ) -> dict[str, Any]:
        matches = [
            item
            for item in self.repository.list_artifacts(user_id, 100)
            if item["artifact_id"] == artifact_id
        ]
        if not matches:
            raise SkillValidationError("作品不存在")
        return matches[0]

    def resolve_artifact_path(self, artifact: dict[str, Any]) -> Path:
        target = (self.artifact_root / artifact["relative_path"]).resolve()
        if target != self.artifact_root and self.artifact_root not in target.parents:
            raise SkillValidationError("作品路径越出受控目录")
        return target

    def delete_artifact(self, artifact_id: str, user_id: str = "default") -> bool:
        artifact = self.repository.delete_artifact(artifact_id, user_id)
        if not artifact:
            return False
        target = self.resolve_artifact_path(artifact)
        if target.is_file():
            target.unlink()
        return True

    def rename_artifact(
        self, artifact_id: str, title: str, user_id: str = "default"
    ) -> dict[str, Any]:
        safe_title = self._text(title, "作品名", 80)
        artifact = self.repository.rename_artifact(artifact_id, user_id, safe_title)
        if not artifact:
            raise SkillValidationError("作品不存在")
        return artifact

    def _write_markdown(
        self,
        *,
        request_id: str,
        user_id: str,
        skill_id: str,
        artifact_type: str,
        title: str,
        summary: str,
        content: str,
        source_memory_ids: list[str],
        metadata: dict[str, Any],
    ) -> dict[str, Any]:
        artifact_id = str(uuid4())
        folder = self.artifact_root / artifact_type
        folder.mkdir(parents=True, exist_ok=True)
        target = (folder / f"{artifact_id}.md").resolve()
        if self.artifact_root not in target.parents:
            raise SkillValidationError("作品路径越出受控目录")
        target.write_text(content, encoding="utf-8")
        artifact = {
            "artifact_id": artifact_id,
            "request_id": request_id,
            "user_id": user_id,
            "pet_id": "slai-pet-xiaoguang",
            "skill_id": skill_id,
            "artifact_type": artifact_type,
            "title": title,
            "summary": summary,
            "relative_path": target.relative_to(self.artifact_root).as_posix(),
            "preview_path": None,
            "mime_type": "text/markdown",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source_memory_ids": source_memory_ids[:10],
            "privacy_level": "private",
            "status": "ready",
            "metadata": metadata,
        }
        try:
            self.repository.save_artifact(
                artifact,
                event={
                    "event_id": f"artifact-{artifact_id}",
                    "request_id": f"artifact:{request_id}",
                    "user_id": user_id,
                    "event_type": "PetArtifactCreated",
                    "payload": {
                        "artifact_id": artifact_id,
                        "skill_id": skill_id,
                        "artifact_type": artifact_type,
                    },
                    "created_at": artifact["created_at"],
                },
            )
        except Exception:
            target.unlink(missing_ok=True)
            raise
        return artifact

    @staticmethod
    def _writing_template(kind: str, topic: str, tone: str) -> tuple[str, str]:
        labels = {
            "story": "小故事",
            "poem": "小诗",
            "diary": "今日小记",
            "letter": "给你的信",
            "memory_note": "共同回忆小记",
        }
        title = f"{labels[kind]}：{topic}"
        if kind == "poem":
            body = f"把{topic}放进掌心，\n让{tone}的光慢慢亮起；\n我们不催促明天，\n只把这一刻好好收起。"
        elif kind == "letter":
            body = f"亲爱的你：\n\n想把关于“{topic}”的一点{tone}送给你。你不需要马上变得完美，愿意继续往前一点点，就已经很闪亮。\n\n小光"
        elif kind == "diary":
            body = f"今天，小光认真记下了“{topic}”。这是一段{tone}的时光，也是一枚可以以后再回来看的小小路标。"
        else:
            body = f"小光沿着“{topic}”的线索走了一小段路。路边的光是{tone}的，它没有替我们决定结局，只提醒我们：共同走过的这一段真实存在。"
        return title, body

    @staticmethod
    def _result(
        artifact: dict[str, Any],
        *,
        duplicate: bool = False,
        degraded_mode: str | None = None,
    ) -> dict[str, Any]:
        return {
            "success": True,
            "skill_id": artifact["skill_id"],
            "request_id": artifact["request_id"],
            "message": "作品已经真实保存到小光的本地作品库。",
            "artifact_ids": [artifact["artifact_id"]],
            "artifact": artifact,
            "error_code": None,
            "degraded_mode": degraded_mode,
            "duplicate": duplicate,
        }
