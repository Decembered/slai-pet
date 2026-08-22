"""Data models for the SLAI Pet state vertical slice."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from typing import Any


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""

    return datetime.now(timezone.utc)


def clamp(value: float, minimum: float = 0.0, maximum: float = 100.0) -> float:
    """Clamp and round a pet attribute to the public 0-100 range."""

    return round(max(minimum, min(maximum, value)), 2)


@dataclass(slots=True)
class PetState:
    """Server-owned source of truth for a pet's current basic state.

    ``hunger`` represents how hungry the pet is, so feeding decreases it.
    All numeric attributes are kept in the inclusive 0-100 range.
    """

    user_id: str = "default"
    hunger: float = 25.0
    energy: float = 80.0
    health: float = 100.0
    mood: float = 75.0
    cleanliness: float = 80.0
    intimacy: float = 10.0
    location: str = "pet_home"
    activity: str = "resting"
    level: int = 1
    experience: int = 0
    maturity: float = 5.0
    last_updated_at: datetime = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.last_updated_at is None:
            self.last_updated_at = utc_now()
        elif self.last_updated_at.tzinfo is None:
            self.last_updated_at = self.last_updated_at.replace(tzinfo=timezone.utc)
        self.normalize()

    def normalize(self) -> None:
        """Enforce public field bounds after every business operation."""

        self.hunger = clamp(self.hunger)
        self.energy = clamp(self.energy)
        self.health = clamp(self.health)
        self.mood = clamp(self.mood)
        self.cleanliness = clamp(self.cleanliness)
        self.intimacy = clamp(self.intimacy)
        self.maturity = clamp(self.maturity)
        self.level = max(1, int(self.level))
        self.experience = max(0, int(self.experience))

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["last_updated_at"] = self.last_updated_at.isoformat()
        return data

    @classmethod
    def from_row(cls, row: Any) -> PetState:
        return cls(
            user_id=row["user_id"],
            hunger=row["hunger"],
            energy=row["energy"],
            health=row["health"],
            mood=row["mood"],
            cleanliness=row["cleanliness"],
            intimacy=row["intimacy"],
            location=row["location"],
            activity=row["activity"],
            level=row["level"],
            experience=row["experience"],
            maturity=row["maturity"],
            last_updated_at=datetime.fromisoformat(row["last_updated_at"]),
        )


@dataclass(frozen=True, slots=True)
class ReactionStage:
    """One non-blocking stage in a visible action performance."""

    name: str
    start_ms: int
    duration_ms: int
    motion: str | None = None
    expression: str | None = None
    bubble: str | None = None
    particle: str | None = None
    sound: str | None = None
    screen_effect: str | None = None
    loop: bool = False
    persistent_activity: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ReactionPlan:
    """Deterministic presentation hints for a committed pet action."""

    kind: str
    animation: str
    fallback_expression: str
    bubble: str
    particle: str | None = None
    sound: str | None = None
    duration_ms: int = 3200
    timeline: tuple[ReactionStage, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["timeline"] = [stage.to_dict() for stage in self.timeline]
        return data


def experience_threshold(level: int) -> int:
    """Experience needed to advance from ``level`` to the next level."""

    return 20 + 10 * (max(1, int(level)) - 1)


@dataclass(slots=True)
class PetGrowth:
    """Public, persistent growth contract from requirements 3.0."""

    user_id: str = "default"
    level: int = 1
    experience_total: int = 0
    maturity: float = 5.0
    first_met_at: datetime = field(default_factory=utc_now)
    last_care_date: date | None = None
    care_streak: int = 0
    skill_mastery: dict[str, int] = field(default_factory=dict)
    unlocked_titles: list[str] = field(default_factory=list)
    last_experience_source: dict[str, Any] | None = None

    def normalize(self) -> None:
        self.level = max(1, int(self.level))
        self.experience_total = max(0, int(self.experience_total))
        self.maturity = clamp(self.maturity)
        self.care_streak = max(0, int(self.care_streak))
        self.skill_mastery = {
            str(key): max(0, min(100, int(value)))
            for key, value in self.skill_mastery.items()
        }
        self.unlocked_titles = list(dict.fromkeys(map(str, self.unlocked_titles)))

    @property
    def experience_before_level(self) -> int:
        return sum(experience_threshold(level) for level in range(1, self.level))

    @property
    def experience_in_level(self) -> int:
        return max(0, self.experience_total - self.experience_before_level)

    @property
    def experience_to_next_level(self) -> int:
        return experience_threshold(self.level)

    def add_experience(self, amount: int) -> list[int]:
        """Add experience and return every newly reached level."""

        self.experience_total += max(0, int(amount))
        reached: list[int] = []
        while self.experience_in_level >= self.experience_to_next_level:
            self.level += 1
            reached.append(self.level)
        self.normalize()
        return reached

    def to_dict(self, today: date | None = None) -> dict[str, Any]:
        self.normalize()
        current_date = today or datetime.now().astimezone().date()
        days_together = max(1, (current_date - self.first_met_at.date()).days + 1)
        return {
            "level": self.level,
            "experience": self.experience_total,
            "experience_total": self.experience_total,
            "experience_in_level": self.experience_in_level,
            "experience_to_next_level": self.experience_to_next_level,
            "maturity": self.maturity,
            "days_together": days_together,
            "care_streak": self.care_streak,
            "skill_mastery": dict(self.skill_mastery),
            "unlocked_titles": list(self.unlocked_titles),
            "last_experience_source": self.last_experience_source,
            "first_met_at": self.first_met_at.isoformat(),
        }


@dataclass(slots=True)
class PetActionResult:
    """Auditable result returned by a state-changing pet action."""

    action: str
    state: PetState
    message: str
    request_id: str
    event_id: str
    duplicate: bool = False
    changes: dict[str, dict[str, Any]] | None = None
    reaction: ReactionPlan | None = None
    growth: PetGrowth | None = None
    level_ups: list[int] | None = None
    experience_limited: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": True,
            "action": self.action,
            "message": self.message,
            "request_id": self.request_id,
            "event_id": self.event_id,
            "duplicate": self.duplicate,
            "changes": self.changes or {},
            "reaction": self.reaction.to_dict() if self.reaction else None,
            "state": self.state.to_dict(),
            "growth": self.growth.to_dict() if self.growth else None,
            "level_ups": self.level_ups or [],
            "experience_limited": self.experience_limited,
        }
