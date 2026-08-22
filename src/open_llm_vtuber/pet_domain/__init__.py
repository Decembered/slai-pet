"""Core SLAI Pet domain services.

The domain package owns persistent pet state and business rules. LLMs and
frontends must use these services (normally through tools) instead of inventing
or directly mutating state.
"""

from .artifact_service import ArtifactService, SkillValidationError
from .memory_service import MemoryService, MemoryValidationError
from .models import PetActionResult, PetGrowth, PetState, ReactionPlan, ReactionStage
from .repository import PetStateRepository
from .state_service import PetStateService
from .world import (
    BehaviorPlanner,
    RoutineScheduler,
    WorldClock,
    WorldEvent,
    WorldService,
)

__all__ = [
    "ArtifactService",
    "BehaviorPlanner",
    "MemoryService",
    "MemoryValidationError",
    "PetActionResult",
    "PetGrowth",
    "PetState",
    "PetStateRepository",
    "PetStateService",
    "ReactionPlan",
    "ReactionStage",
    "RoutineScheduler",
    "SkillValidationError",
    "WorldClock",
    "WorldEvent",
    "WorldService",
]
