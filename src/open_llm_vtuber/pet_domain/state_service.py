"""Business rules for querying and caring for the SLAI Pet.

Every numeric rule for a pet action lives here: the HTTP routes, the MCP tools
and the browser must never invent their own deltas.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from uuid import uuid4

from .models import (
    PetActionResult,
    PetGrowth,
    PetState,
    ReactionPlan,
    ReactionStage,
    utc_now,
)
from .repository import PetStateRepository


class PetStateService:
    """Own pet state, elapsed-time decay, and idempotent actions."""

    CARE_EXPERIENCE_DAILY_CAP = 40
    SKILL_EXPERIENCE_DAILY_CAP = 30

    def __init__(
        self,
        repository: PetStateRepository,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.repository = repository
        self.clock = clock

    def get_pet_state(self, user_id: str = "default") -> PetState:
        now = self._now()
        state = self.repository.get_state(user_id)
        if state is None:
            state = PetState(user_id=user_id, last_updated_at=now)
            self.repository.save_state(state)
            return state

        decayed = self._apply_elapsed_time(state, now)
        self.repository.save_state(decayed)
        return decayed

    def get_pet_growth(self, user_id: str = "default") -> PetGrowth:
        state = self.get_pet_state(user_id)
        growth = self.repository.get_growth(
            user_id, first_met_at=state.last_updated_at.isoformat()
        )
        # One compatibility cycle: legacy state fields mirror the public
        # PetGrowth contract, never the other way around.
        if (
            state.level != growth.level
            or state.experience != growth.experience_total
            or state.maturity != growth.maturity
        ):
            state.level = growth.level
            state.experience = growth.experience_total
            state.maturity = growth.maturity
            self.repository.save_state(state)
        return growth

    def feed_pet(
        self,
        user_id: str = "default",
        food: str = "小鱼干",
        request_id: str | None = None,
    ) -> PetActionResult:
        """Feed the pet once: hunger drops, mood and intimacy rise."""

        def mutate(state: PetState) -> None:
            state.hunger -= 30
            state.mood += 8
            state.intimacy += 3
            state.energy += 2
            state.activity = "eating"
            state.location = "pet_home"

        return self._commit_action(
            user_id=user_id,
            action="feed_pet",
            event_type="PetFed",
            request_id=request_id,
            mutate=mutate,
            reaction=ReactionPlan(
                kind="feed_success",
                animation="eat",
                fallback_expression="joy",
                bubble=f"好香！谢谢你的{food}！",
                particle="fish",
                sound="feed_chime",
                duration_ms=3200,
                timeline=(
                    ReactionStage(
                        "anticipation",
                        0,
                        260,
                        expression="joy",
                        bubble="闻到香味啦！",
                        screen_effect="feed-focus",
                    ),
                    ReactionStage(
                        "main",
                        220,
                        1900,
                        motion="eat",
                        particle="fish",
                        sound="feed_chime",
                        screen_effect="feed-swoop",
                    ),
                    ReactionStage(
                        "impact",
                        1250,
                        900,
                        expression="joy",
                        bubble=f"好香！谢谢你的{food}！",
                        particle="fish",
                        screen_effect="feed-impact",
                    ),
                    ReactionStage("settle", 2300, 900, expression="joy"),
                ),
            ),
            message=f"宠物吃下了{food}，饥饿度下降，心情和亲密度上升。",
            duplicate_message=f"这次喂食已经完成过了，不会重复吃掉{food}。",
            extra_payload={"food": food},
            base_experience=2,
        )

    def play_with_pet(
        self,
        user_id: str = "default",
        game: str = "追激光笔",
        request_id: str | None = None,
    ) -> PetActionResult:
        """Play once: energy is spent, mood, intimacy and experience rise."""

        def mutate(state: PetState) -> None:
            state.energy -= 12
            state.mood += 12
            state.intimacy += 5
            state.activity = "playing"
            state.location = "pet_home"

        return self._commit_action(
            user_id=user_id,
            action="play_with_pet",
            event_type="PetPlayed",
            request_id=request_id,
            mutate=mutate,
            reaction=ReactionPlan(
                kind="play_success",
                animation="play",
                fallback_expression="joy",
                bubble=f"{game}好好玩！再来一次嘛～",
                particle="star",
                sound="play_chime",
                duration_ms=3000,
                timeline=(
                    ReactionStage(
                        "anticipation",
                        0,
                        240,
                        expression="joy",
                        bubble="来追我呀！",
                        screen_effect="play-bounce",
                    ),
                    ReactionStage(
                        "main",
                        180,
                        2100,
                        motion="play",
                        particle="star",
                        sound="play_chime",
                        screen_effect="play-chase",
                    ),
                    ReactionStage(
                        "impact",
                        1200,
                        1000,
                        expression="joy",
                        particle="star",
                        screen_effect="play-impact",
                    ),
                    ReactionStage("settle", 2300, 700, expression="joy"),
                ),
            ),
            message=f"宠物和你玩了{game}，精力下降，心情和亲密度上升。",
            duplicate_message=f"这次{game}已经玩过了，不会重复记一次。",
            extra_payload={"game": game},
            base_experience=3,
        )

    def clean_pet(
        self,
        user_id: str = "default",
        method: str = "洗澡",
        request_id: str | None = None,
    ) -> PetActionResult:
        """Clean the pet once: cleanliness rises, mood improves slightly."""

        def mutate(state: PetState) -> None:
            state.cleanliness += 35
            state.mood += 4
            state.intimacy += 1
            state.energy -= 3
            state.activity = "bathing"
            state.location = "pet_home"

        return self._commit_action(
            user_id=user_id,
            action="clean_pet",
            event_type="PetCleaned",
            request_id=request_id,
            mutate=mutate,
            reaction=ReactionPlan(
                kind="clean_success",
                animation="clean",
                fallback_expression="joy",
                bubble=f"{method}完毕，香喷喷的！",
                particle="bubble",
                sound="clean_chime",
                duration_ms=3200,
                timeline=(
                    ReactionStage(
                        "anticipation",
                        0,
                        300,
                        expression="neutral",
                        bubble="要洗得亮晶晶！",
                        screen_effect="clean-mist",
                    ),
                    ReactionStage(
                        "main",
                        250,
                        2100,
                        motion="clean",
                        particle="bubble",
                        sound="clean_chime",
                        screen_effect="clean-rise",
                    ),
                    ReactionStage(
                        "impact",
                        1450,
                        900,
                        expression="joy",
                        bubble=f"{method}完毕，香喷喷的！",
                        particle="bubble",
                        screen_effect="clean-sparkle",
                    ),
                    ReactionStage("settle", 2400, 800, expression="joy"),
                ),
            ),
            message=f"宠物完成了{method}，清洁度上升。",
            duplicate_message=f"这次{method}已经完成过了，不会重复清洁。",
            extra_payload={"method": method},
            base_experience=1,
        )

    def put_pet_to_sleep(
        self,
        user_id: str = "default",
        request_id: str | None = None,
    ) -> PetActionResult:
        """Send the pet to sleep: energy then recovers while time passes."""

        def mutate(state: PetState) -> None:
            state.energy += 10
            state.health += 2
            state.mood += 2
            state.activity = "sleeping"
            state.location = "pet_home"

        return self._commit_action(
            user_id=user_id,
            action="put_pet_to_sleep",
            event_type="PetSlept",
            request_id=request_id,
            mutate=mutate,
            reaction=ReactionPlan(
                kind="sleep_success",
                animation="sleep",
                fallback_expression="neutral",
                bubble="Zzz… 我先睡一会儿，晚安～",
                particle="zzz",
                sound="sleep_chime",
                duration_ms=3600,
                timeline=(
                    ReactionStage(
                        "anticipation",
                        0,
                        450,
                        expression="neutral",
                        bubble="眼皮变得沉沉的啦…",
                        screen_effect="sleep-dim",
                    ),
                    ReactionStage(
                        "main",
                        350,
                        2300,
                        motion="sleep",
                        particle="zzz",
                        sound="sleep_chime",
                        screen_effect="sleep-settle",
                    ),
                    ReactionStage(
                        "impact",
                        1750,
                        1200,
                        particle="zzz",
                        screen_effect="sleep-night",
                    ),
                    ReactionStage(
                        "settle",
                        2800,
                        800,
                        bubble="Zzz…晚安～",
                        loop=True,
                        persistent_activity="sleeping",
                    ),
                ),
            ),
            message="宠物进入睡眠，精力会随着时间逐步恢复。",
            duplicate_message="宠物已经因为这次请求睡下了，不会重复记录。",
            base_experience=1,
        )

    def complete_skill(
        self,
        *,
        user_id: str,
        skill_id: str,
        request_id: str,
        base_experience: int = 5,
        mastery_delta: int = 3,
    ) -> dict[str, object]:
        """Reward one idempotent, genuinely completed local Skill."""

        existing = self.repository.get_event_by_request(request_id)
        if existing:
            return {
                "duplicate": True,
                "event_id": existing["event_id"],
                "growth": self.get_pet_growth(user_id).to_dict(),
            }
        state = self.get_pet_state(user_id)
        growth = self.repository.get_growth(
            user_id, first_met_at=state.last_updated_at.isoformat()
        )
        now = self._now()
        local_date = now.astimezone().date()
        earned = self.repository.get_daily_experience(
            user_id, local_date.isoformat(), "skill"
        )
        granted = max(
            0,
            min(int(base_experience), self.SKILL_EXPERIENCE_DAILY_CAP - earned),
        )
        level_ups = growth.add_experience(granted)
        growth.skill_mastery[skill_id] = min(
            100, growth.skill_mastery.get(skill_id, 0) + max(0, int(mastery_delta))
        )
        growth.maturity += granted * 0.2
        growth.last_experience_source = {
            "kind": f"skill:{skill_id}",
            "amount": granted,
            "at": now.isoformat(),
        }
        growth.normalize()
        state.level = growth.level
        state.experience = growth.experience_total
        state.maturity = growth.maturity
        state.last_updated_at = now
        state.normalize()
        event_id = str(uuid4())
        payload = {
            "action": "complete_skill",
            "skill_id": skill_id,
            "state_after": state.to_dict(),
            "growth": growth.to_dict(local_date),
            "changes": {},
            "experience_granted": granted,
        }
        self.repository.save_action_with_growth(
            state,
            growth,
            event_id=event_id,
            request_id=request_id,
            event_type="PetSkillCompleted",
            payload=payload,
            local_date=local_date.isoformat(),
            source_group="skill",
            experience_granted=granted,
            level_ups=level_ups,
        )
        return {
            "duplicate": False,
            "event_id": event_id,
            "growth": growth.to_dict(local_date),
            "level_ups": level_ups,
            "experience_limited": granted < int(base_experience),
        }

    def _commit_action(
        self,
        *,
        user_id: str,
        action: str,
        event_type: str,
        request_id: str | None,
        mutate: Callable[[PetState], None],
        reaction: ReactionPlan,
        message: str,
        duplicate_message: str,
        extra_payload: dict[str, object] | None = None,
        base_experience: int = 0,
    ) -> PetActionResult:
        """Apply one action atomically, idempotently and with audit events.

        Retrying with the same ``request_id`` never changes the state twice and
        never replays a reaction, which is what keeps the LLM, the HTTP button
        and the MCP process from double-counting the same intent.
        """

        request_id = request_id or str(uuid4())
        existing = self.repository.get_event_by_request(request_id)
        if existing:
            growth = self.get_pet_growth(user_id)
            return PetActionResult(
                action=action,
                state=self.get_pet_state(user_id),
                message=duplicate_message,
                request_id=request_id,
                event_id=existing["event_id"],
                duplicate=True,
                growth=growth,
            )

        state = self.get_pet_state(user_id)
        growth = self.repository.get_growth(
            user_id, first_met_at=state.last_updated_at.isoformat()
        )
        before = state.to_dict()
        mutate(state)
        state.last_updated_at = self._now()
        local_date = state.last_updated_at.astimezone().date()
        earned_today = self.repository.get_daily_experience(
            user_id, local_date.isoformat(), "care"
        )
        experience_granted = max(
            0,
            min(int(base_experience), self.CARE_EXPERIENCE_DAILY_CAP - earned_today),
        )
        level_ups = growth.add_experience(experience_granted)
        growth.maturity += experience_granted * 0.18
        growth.last_experience_source = {
            "kind": action,
            "amount": experience_granted,
            "at": state.last_updated_at.isoformat(),
        }
        if growth.last_care_date != local_date:
            if growth.last_care_date and (local_date - growth.last_care_date).days == 1:
                growth.care_streak += 1
            else:
                growth.care_streak = 1
            growth.last_care_date = local_date
        for level in level_ups:
            title = "初露光芒" if level == 2 else f"闪耀伙伴 Lv.{level}"
            if title not in growth.unlocked_titles:
                growth.unlocked_titles.append(title)
        growth.normalize()
        state.level = growth.level
        state.experience = growth.experience_total
        state.maturity = growth.maturity
        state.normalize()
        after = state.to_dict()
        changes = self._state_changes(before, after)

        event_id = str(uuid4())
        payload: dict[str, object] = {
            "action": action,
            "state_after": after,
            "changes": changes,
            "reaction": reaction.to_dict(),
            "growth": growth.to_dict(local_date),
            "experience_granted": experience_granted,
            "experience_limited": experience_granted < int(base_experience),
        }
        if extra_payload:
            payload.update(extra_payload)
        self.repository.save_action_with_growth(
            state,
            growth,
            event_id=event_id,
            request_id=request_id,
            event_type=event_type,
            payload=payload,
            local_date=local_date.isoformat(),
            source_group="care",
            experience_granted=experience_granted,
            level_ups=level_ups,
        )
        actual_message = message
        if action == "feed_pet" and "hunger" not in changes:
            actual_message = "小光已经吃饱了；这次照料没有产生虚假的饱腹变化。"
        if experience_granted < int(base_experience):
            actual_message += " 今日照料经验已达上限，动作和陪伴仍然有效。"
        return PetActionResult(
            action=action,
            state=state,
            message=actual_message,
            request_id=request_id,
            event_id=event_id,
            changes=changes,
            reaction=reaction,
            growth=growth,
            level_ups=level_ups,
            experience_limited=experience_granted < int(base_experience),
        )

    @staticmethod
    def _state_changes(
        before: dict[str, object], after: dict[str, object]
    ) -> dict[str, dict[str, object]]:
        """Return public state deltas used by UI animation and event consumers."""

        fields = (
            "hunger",
            "energy",
            "health",
            "mood",
            "cleanliness",
            "intimacy",
            "location",
            "activity",
            "level",
            "experience",
            "maturity",
        )
        changes: dict[str, dict[str, object]] = {}
        for field in fields:
            previous = before[field]
            current = after[field]
            if previous == current:
                continue
            change: dict[str, object] = {"before": previous, "after": current}
            if isinstance(previous, (int, float)) and isinstance(current, (int, float)):
                change["delta"] = round(current - previous, 2)
            changes[field] = change
        return changes

    def _apply_elapsed_time(self, state: PetState, now: datetime) -> PetState:
        elapsed_seconds = max(0.0, (now - state.last_updated_at).total_seconds())
        elapsed_hours = min(elapsed_seconds / 3600.0, 72.0)
        if elapsed_hours < 0.01:
            return replace(state, last_updated_at=now)

        if state.activity == "sleeping":
            # Sleeping is a persisted behaviour, not a one-off animation: the
            # pet keeps recovering while the app is closed.
            state.energy += 6.0 * elapsed_hours
            state.health += 0.5 * elapsed_hours
            state.mood += 1.0 * elapsed_hours
            state.hunger += 1.0 * elapsed_hours
            state.cleanliness -= 0.2 * elapsed_hours
            if state.energy >= 100:
                state.activity = "resting"
        else:
            state.hunger += 2.0 * elapsed_hours
            state.energy -= 1.0 * elapsed_hours
            state.cleanliness -= 0.5 * elapsed_hours
            if state.hunger >= 80:
                state.mood -= 1.0 * elapsed_hours
            if state.energy <= 20:
                state.activity = "tired"
        state.last_updated_at = now
        state.normalize()
        return state

    def _now(self) -> datetime:
        value = self.clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
