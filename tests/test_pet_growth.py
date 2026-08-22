"""Requirements 3.0 growth, caps, migration and visible reaction contracts."""

from __future__ import annotations

import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from open_llm_vtuber.pet_domain import PetStateRepository, PetStateService


class MutableClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def __call__(self) -> datetime:
        return self.value


class GrowthTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path.cwd() / "tmp" / "tests"
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / f"growth-{uuid4()}.db"
        self.addCleanup(self.path.unlink, missing_ok=True)
        self.clock = MutableClock(datetime(2026, 8, 22, 8, tzinfo=timezone.utc))
        self.repository = PetStateRepository(self.path)
        self.service = PetStateService(self.repository, self.clock)

    def test_growth_contract_starts_at_zero_experience(self) -> None:
        growth = self.service.get_pet_growth("owner")

        data = growth.to_dict(self.clock.value.date())
        self.assertEqual(data["level"], 1)
        self.assertEqual(data["experience_total"], 0)
        self.assertEqual(data["experience_in_level"], 0)
        self.assertEqual(data["experience_to_next_level"], 20)
        self.assertEqual(data["days_together"], 1)

    def test_experience_overflow_enters_the_next_level_once(self) -> None:
        results = [
            self.service.play_with_pet(user_id="owner", request_id=f"play-{index}")
            for index in range(7)
        ]

        growth = results[-1].growth.to_dict(self.clock.value.date())
        self.assertEqual(growth["level"], 2)
        self.assertEqual(growth["experience_total"], 21)
        self.assertEqual(growth["experience_in_level"], 1)
        self.assertEqual(growth["experience_to_next_level"], 30)
        self.assertEqual(results[-1].level_ups, [2])
        level_events = [
            event
            for event in self.repository.list_events_after(0, "owner", 100)
            if event["event_type"] == "PetLeveledUp"
        ]
        self.assertEqual(len(level_events), 1)

    def test_duplicate_request_never_rewards_growth_twice(self) -> None:
        first = self.service.feed_pet(user_id="owner", request_id="same")
        second = self.service.feed_pet(user_id="owner", request_id="same")

        self.assertFalse(first.duplicate)
        self.assertTrue(second.duplicate)
        self.assertEqual(first.growth.experience_total, second.growth.experience_total)

    def test_daily_care_cap_stops_experience_not_the_action(self) -> None:
        last = None
        for index in range(15):
            last = self.service.play_with_pet(
                user_id="owner", request_id=f"cap-{index}"
            )

        self.assertEqual(last.growth.experience_total, 40)
        self.assertTrue(last.experience_limited)
        self.assertIn("经验已达上限", last.message)
        self.assertEqual(last.state.activity, "playing")

    def test_care_streak_changes_only_when_the_local_day_changes(self) -> None:
        first = self.service.feed_pet(user_id="owner", request_id="day-1")
        same_day = self.service.clean_pet(user_id="owner", request_id="day-1b")
        self.clock.value += timedelta(days=1)
        next_day = self.service.feed_pet(user_id="owner", request_id="day-2")

        self.assertEqual(first.growth.care_streak, 1)
        self.assertEqual(same_day.growth.care_streak, 1)
        self.assertEqual(next_day.growth.care_streak, 2)

    def test_full_pet_reports_no_fake_satiety_change(self) -> None:
        state = self.service.get_pet_state("owner")
        state.hunger = 0
        self.repository.save_state(state)

        result = self.service.feed_pet(user_id="owner", request_id="full")

        self.assertNotIn("hunger", result.changes)
        self.assertIn("已经吃饱", result.message)

    def test_each_reaction_has_four_visible_timeline_stages(self) -> None:
        results = (
            self.service.feed_pet(user_id="a", request_id="feed"),
            self.service.play_with_pet(user_id="b", request_id="play"),
            self.service.clean_pet(user_id="c", request_id="clean"),
            self.service.put_pet_to_sleep(user_id="d", request_id="sleep"),
        )
        for result in results:
            with self.subTest(action=result.action):
                stages = result.reaction.to_dict()["timeline"]
                self.assertEqual(
                    [stage["name"] for stage in stages],
                    ["anticipation", "main", "impact", "settle"],
                )
                self.assertTrue(any(stage["screen_effect"] for stage in stages))


class MigrationTests(unittest.TestCase):
    def test_old_state_database_is_migrated_without_losing_state(self) -> None:
        root = Path.cwd() / "tmp" / "tests"
        root.mkdir(parents=True, exist_ok=True)
        path = root / f"migration-{uuid4()}.db"
        self.addCleanup(path.unlink, missing_ok=True)
        with sqlite3.connect(path) as connection:
            connection.execute(
                """
                CREATE TABLE pet_state (
                    user_id TEXT PRIMARY KEY, hunger REAL NOT NULL, energy REAL NOT NULL,
                    health REAL NOT NULL, mood REAL NOT NULL, cleanliness REAL NOT NULL,
                    intimacy REAL NOT NULL, location TEXT NOT NULL, activity TEXT NOT NULL,
                    level INTEGER NOT NULL, experience INTEGER NOT NULL, maturity REAL NOT NULL,
                    last_updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "INSERT INTO pet_state VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "owner",
                    60,
                    70,
                    90,
                    80,
                    55,
                    12,
                    "pet_home",
                    "resting",
                    1,
                    0,
                    5,
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

        repository = PetStateRepository(path)

        self.assertEqual(repository.get_state("owner").hunger, 60)
        self.assertEqual(repository.get_growth("owner").experience_total, 0)


if __name__ == "__main__":
    unittest.main()
