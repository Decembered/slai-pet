"""SQLite persistence for SLAI Pet's initial state vertical slice."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from .models import PetGrowth, PetState

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS pet_state (
    user_id TEXT PRIMARY KEY,
    hunger REAL NOT NULL,
    energy REAL NOT NULL,
    health REAL NOT NULL,
    mood REAL NOT NULL,
    cleanliness REAL NOT NULL,
    intimacy REAL NOT NULL,
    location TEXT NOT NULL,
    activity TEXT NOT NULL,
    level INTEGER NOT NULL,
    experience INTEGER NOT NULL,
    maturity REAL NOT NULL,
    last_updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pet_events (
    event_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE,
    user_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pet_events_user_created
ON pet_events(user_id, created_at);

CREATE TABLE IF NOT EXISTS pet_world_events (
    event_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    behavior TEXT NOT NULL,
    reason TEXT NOT NULL,
    started_at TEXT NOT NULL,
    expected_end_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pet_world_events_user_started
ON pet_world_events(user_id, started_at);

CREATE TABLE IF NOT EXISTS pet_growth (
    user_id TEXT PRIMARY KEY,
    level INTEGER NOT NULL,
    experience_total INTEGER NOT NULL,
    maturity REAL NOT NULL,
    first_met_at TEXT NOT NULL,
    last_care_date TEXT,
    care_streak INTEGER NOT NULL,
    skill_mastery_json TEXT NOT NULL,
    unlocked_titles_json TEXT NOT NULL,
    last_experience_source_json TEXT
);

CREATE TABLE IF NOT EXISTS pet_experience_daily (
    user_id TEXT NOT NULL,
    local_date TEXT NOT NULL,
    source_group TEXT NOT NULL,
    earned INTEGER NOT NULL,
    PRIMARY KEY (user_id, local_date, source_group)
);

CREATE TABLE IF NOT EXISTS pet_life_events (
    event_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT NOT NULL,
    progress_delta REAL NOT NULL,
    summary TEXT NOT NULL,
    artifact_id TEXT,
    metadata_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pet_life_events_user_ended
ON pet_life_events(user_id, ended_at DESC);

CREATE TABLE IF NOT EXISTS pet_daily_notes (
    user_id TEXT NOT NULL,
    local_date TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    event_count INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, local_date)
);

CREATE TABLE IF NOT EXISTS pet_social_bonds (
    user_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    display_name TEXT NOT NULL,
    closeness INTEGER NOT NULL,
    last_met_at TEXT,
    shared_events INTEGER NOT NULL,
    PRIMARY KEY (user_id, character_id)
);

CREATE TABLE IF NOT EXISTS pet_memory_candidates (
    candidate_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source_ids_json TEXT NOT NULL,
    confidence REAL NOT NULL,
    importance INTEGER NOT NULL,
    privacy_level TEXT NOT NULL,
    sensitive INTEGER NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    tags_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pet_memory_candidates_user_status
ON pet_memory_candidates(user_id, status, created_at DESC);

CREATE TABLE IF NOT EXISTS pet_memories (
    memory_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    normalized_title TEXT NOT NULL,
    summary TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source_ids_json TEXT NOT NULL,
    confidence REAL NOT NULL,
    importance INTEGER NOT NULL,
    privacy_level TEXT NOT NULL,
    status TEXT NOT NULL,
    pinned INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_recalled_at TEXT,
    expires_at TEXT,
    tags_json TEXT NOT NULL,
    UNIQUE(user_id, category, normalized_title)
);

CREATE INDEX IF NOT EXISTS idx_pet_memories_user_status_updated
ON pet_memories(user_id, status, pinned DESC, updated_at DESC);

CREATE TABLE IF NOT EXISTS pet_memory_audit (
    audit_id TEXT PRIMARY KEY,
    memory_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    action TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pet_artifacts (
    artifact_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE,
    user_id TEXT NOT NULL,
    pet_id TEXT NOT NULL,
    skill_id TEXT NOT NULL,
    artifact_type TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    preview_path TEXT,
    mime_type TEXT NOT NULL,
    created_at TEXT NOT NULL,
    source_memory_ids_json TEXT NOT NULL,
    privacy_level TEXT NOT NULL,
    status TEXT NOT NULL,
    metadata_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pet_artifacts_user_created
ON pet_artifacts(user_id, created_at DESC);
"""


class PetStateRepository:
    """Small repository with explicit transactions and no framework coupling."""

    def __init__(self, database_path: str | Path = "data/pet.db") -> None:
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """Commit or roll back a transaction and always release the file handle."""

        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.executescript(SCHEMA_SQL)

    def get_state(self, user_id: str) -> PetState | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM pet_state WHERE user_id = ?", (user_id,)
            ).fetchone()
        return PetState.from_row(row) if row else None

    def save_state(self, state: PetState) -> None:
        state.normalize()
        values = self._state_values(state)
        with self._connection() as connection:
            self._upsert_state(connection, values)

    def get_event_by_request(self, request_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM pet_events WHERE request_id = ?", (request_id,)
            ).fetchone()
        if not row:
            return None
        return {
            "event_id": row["event_id"],
            "request_id": row["request_id"],
            "user_id": row["user_id"],
            "event_type": row["event_type"],
            "payload": json.loads(row["payload_json"]),
            "created_at": row["created_at"],
        }

    def get_latest_event_sequence(self, user_id: str) -> int:
        """Return the latest SQLite event sequence for reconnect baselines."""

        with self._connection() as connection:
            row = connection.execute(
                "SELECT COALESCE(MAX(rowid), 0) AS sequence "
                "FROM pet_events WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        return int(row["sequence"])

    def list_events_after(
        self,
        sequence: int,
        user_id: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Read committed events after a per-connection sequence cursor."""

        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT rowid AS sequence, *
                FROM pet_events
                WHERE user_id = ? AND rowid > ?
                ORDER BY rowid ASC
                LIMIT ?
                """,
                (user_id, max(0, sequence), max(1, min(limit, 200))),
            ).fetchall()
        return [
            {
                "sequence": int(row["sequence"]),
                "event_id": row["event_id"],
                "request_id": row["request_id"],
                "user_id": row["user_id"],
                "event_type": row["event_type"],
                "payload": json.loads(row["payload_json"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def save_state_with_event(
        self,
        state: PetState,
        *,
        event_id: str,
        request_id: str,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        """Atomically persist state and its corresponding audit event."""

        state.normalize()
        values = self._state_values(state)
        with self._connection() as connection:
            self._upsert_state(connection, values)
            connection.execute(
                """
                INSERT INTO pet_events (
                    event_id, request_id, user_id, event_type,
                    payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    request_id,
                    state.user_id,
                    event_type,
                    json.dumps(payload, ensure_ascii=False),
                    state.last_updated_at.isoformat(),
                ),
            )

    def append_event(
        self,
        *,
        event_id: str,
        request_id: str,
        user_id: str,
        event_type: str,
        payload: dict[str, Any],
        created_at: str,
    ) -> None:
        """Append a minimal non-state domain event to the shared event stream."""

        with self._connection() as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO pet_events (
                    event_id, request_id, user_id, event_type,
                    payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    request_id,
                    user_id,
                    event_type,
                    json.dumps(payload, ensure_ascii=False),
                    created_at,
                ),
            )

    # ------------------------------------------------------------------
    # growth (requirements 3.0)
    # ------------------------------------------------------------------
    def get_growth(self, user_id: str, *, first_met_at: str | None = None) -> PetGrowth:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM pet_growth WHERE user_id = ?", (user_id,)
            ).fetchone()
            if row is None:
                growth = PetGrowth(
                    user_id=user_id,
                    first_met_at=(
                        PetState(user_id=user_id).last_updated_at
                        if first_met_at is None
                        else datetime.fromisoformat(first_met_at)
                    ),
                )
                self._upsert_growth(connection, growth)
                return growth
        return self._growth_from_row(row)

    def get_daily_experience(
        self, user_id: str, local_date: str, source_group: str
    ) -> int:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT earned FROM pet_experience_daily
                WHERE user_id = ? AND local_date = ? AND source_group = ?
                """,
                (user_id, local_date, source_group),
            ).fetchone()
        return int(row["earned"]) if row else 0

    def save_action_with_growth(
        self,
        state: PetState,
        growth: PetGrowth,
        *,
        event_id: str,
        request_id: str,
        event_type: str,
        payload: dict[str, Any],
        local_date: str,
        source_group: str,
        experience_granted: int,
        level_ups: list[int],
    ) -> None:
        """Atomically persist action state, growth, XP cap and level events."""

        state.normalize()
        growth.normalize()
        with self._connection() as connection:
            self._upsert_state(connection, self._state_values(state))
            self._upsert_growth(connection, growth)
            if experience_granted:
                connection.execute(
                    """
                    INSERT INTO pet_experience_daily (
                        user_id, local_date, source_group, earned
                    ) VALUES (?, ?, ?, ?)
                    ON CONFLICT(user_id, local_date, source_group) DO UPDATE SET
                        earned = earned + excluded.earned
                    """,
                    (state.user_id, local_date, source_group, experience_granted),
                )
            connection.execute(
                """
                INSERT INTO pet_events (
                    event_id, request_id, user_id, event_type,
                    payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    request_id,
                    state.user_id,
                    event_type,
                    json.dumps(payload, ensure_ascii=False),
                    state.last_updated_at.isoformat(),
                ),
            )
            for level in level_ups:
                connection.execute(
                    """
                    INSERT INTO pet_events (
                        event_id, request_id, user_id, event_type,
                        payload_json, created_at
                    ) VALUES (?, ?, ?, 'PetLeveledUp', ?, ?)
                    """,
                    (
                        f"{event_id}-level-{level}",
                        f"{request_id}:level:{level}",
                        state.user_id,
                        json.dumps(
                            {
                                "level": level,
                                "growth": growth.to_dict(),
                                "state_after": state.to_dict(),
                            },
                            ensure_ascii=False,
                        ),
                        state.last_updated_at.isoformat(),
                    ),
                )

    @staticmethod
    def _growth_from_row(row: sqlite3.Row) -> PetGrowth:
        from datetime import date, datetime

        source = row["last_experience_source_json"]
        return PetGrowth(
            user_id=row["user_id"],
            level=row["level"],
            experience_total=row["experience_total"],
            maturity=row["maturity"],
            first_met_at=datetime.fromisoformat(row["first_met_at"]),
            last_care_date=(
                date.fromisoformat(row["last_care_date"])
                if row["last_care_date"]
                else None
            ),
            care_streak=row["care_streak"],
            skill_mastery=json.loads(row["skill_mastery_json"]),
            unlocked_titles=json.loads(row["unlocked_titles_json"]),
            last_experience_source=json.loads(source) if source else None,
        )

    @staticmethod
    def _upsert_growth(connection: sqlite3.Connection, growth: PetGrowth) -> None:
        growth.normalize()
        connection.execute(
            """
            INSERT INTO pet_growth (
                user_id, level, experience_total, maturity, first_met_at,
                last_care_date, care_streak, skill_mastery_json,
                unlocked_titles_json, last_experience_source_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                level = excluded.level,
                experience_total = excluded.experience_total,
                maturity = excluded.maturity,
                last_care_date = excluded.last_care_date,
                care_streak = excluded.care_streak,
                skill_mastery_json = excluded.skill_mastery_json,
                unlocked_titles_json = excluded.unlocked_titles_json,
                last_experience_source_json = excluded.last_experience_source_json
            """,
            (
                growth.user_id,
                growth.level,
                growth.experience_total,
                growth.maturity,
                growth.first_met_at.isoformat(),
                growth.last_care_date.isoformat() if growth.last_care_date else None,
                growth.care_streak,
                json.dumps(growth.skill_mastery, ensure_ascii=False),
                json.dumps(growth.unlocked_titles, ensure_ascii=False),
                (
                    json.dumps(growth.last_experience_source, ensure_ascii=False)
                    if growth.last_experience_source
                    else None
                ),
            ),
        )

    # ------------------------------------------------------------------
    # life events and local NPC relationships
    # ------------------------------------------------------------------
    def save_life_event(self, event: dict[str, Any]) -> bool:
        with self._connection() as connection:
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO pet_life_events (
                    event_id, user_id, kind, started_at, ended_at,
                    progress_delta, summary, artifact_id, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event["event_id"],
                    event["user_id"],
                    event["kind"],
                    event["started_at"],
                    event["ended_at"],
                    event.get("progress_delta", 0),
                    event["summary"],
                    event.get("artifact_id"),
                    json.dumps(event.get("metadata", {}), ensure_ascii=False),
                ),
            )
        return cursor.rowcount > 0

    def list_life_events(self, user_id: str, limit: int = 3) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM pet_life_events WHERE user_id = ?
                ORDER BY ended_at DESC LIMIT ?
                """,
                (user_id, max(1, min(limit, 50))),
            ).fetchall()
        return [
            {
                "event_id": row["event_id"],
                "user_id": row["user_id"],
                "kind": row["kind"],
                "started_at": row["started_at"],
                "ended_at": row["ended_at"],
                "progress_delta": row["progress_delta"],
                "summary": row["summary"],
                "artifact_id": row["artifact_id"],
                "metadata": json.loads(row["metadata_json"]),
            }
            for row in rows
        ]

    def save_daily_note(self, note: dict[str, Any]) -> dict[str, Any]:
        """Keep exactly one compact life note per user and local calendar day."""

        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO pet_daily_notes (
                    user_id, local_date, title, summary, event_count,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, local_date) DO UPDATE SET
                    title = excluded.title,
                    summary = excluded.summary,
                    event_count = excluded.event_count,
                    updated_at = excluded.updated_at
                """,
                (
                    note["user_id"],
                    note["local_date"],
                    note["title"],
                    note["summary"],
                    int(note.get("event_count", 0)),
                    note["created_at"],
                    note["updated_at"],
                ),
            )
            row = connection.execute(
                "SELECT * FROM pet_daily_notes WHERE user_id = ? AND local_date = ?",
                (note["user_id"], note["local_date"]),
            ).fetchone()
        return dict(row)

    def touch_social_bond(
        self,
        user_id: str,
        character_id: str,
        display_name: str,
        met_at: str,
        delta: int = 1,
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO pet_social_bonds (
                    user_id, character_id, display_name, closeness,
                    last_met_at, shared_events
                ) VALUES (?, ?, ?, ?, ?, 1)
                ON CONFLICT(user_id, character_id) DO UPDATE SET
                    display_name = excluded.display_name,
                    closeness = MIN(100, closeness + excluded.closeness),
                    last_met_at = excluded.last_met_at,
                    shared_events = shared_events + 1
                """,
                (user_id, character_id, display_name, max(0, delta), met_at),
            )

    def list_social_bonds(self, user_id: str, limit: int = 5) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM pet_social_bonds WHERE user_id = ?
                ORDER BY closeness DESC, last_met_at DESC LIMIT ?
                """,
                (user_id, max(1, min(limit, 20))),
            ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------
    # long-term memory
    # ------------------------------------------------------------------
    def save_memory_candidate(self, candidate: dict[str, Any]) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO pet_memory_candidates (
                    candidate_id, user_id, category, title, summary,
                    source_type, source_ids_json, confidence, importance,
                    privacy_level, sensitive, status, created_at, updated_at,
                    tags_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    candidate["candidate_id"],
                    candidate["user_id"],
                    candidate["category"],
                    candidate["title"],
                    candidate["summary"],
                    candidate["source_type"],
                    json.dumps(candidate.get("source_ids", []), ensure_ascii=False),
                    candidate["confidence"],
                    candidate["importance"],
                    candidate["privacy_level"],
                    int(candidate.get("sensitive", False)),
                    candidate["status"],
                    candidate["created_at"],
                    candidate["updated_at"],
                    json.dumps(candidate.get("tags", []), ensure_ascii=False),
                ),
            )

    def get_memory_candidate(self, candidate_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM pet_memory_candidates WHERE candidate_id = ?",
                (candidate_id,),
            ).fetchone()
        return self._candidate_row(row) if row else None

    def list_memory_candidates(
        self, user_id: str, status: str = "pending", limit: int = 50
    ) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM pet_memory_candidates
                WHERE user_id = ? AND status = ?
                ORDER BY created_at DESC LIMIT ?
                """,
                (user_id, status, max(1, min(limit, 100))),
            ).fetchall()
        return [self._candidate_row(row) for row in rows]

    def update_memory_candidate_status(
        self, candidate_id: str, status: str, updated_at: str
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                UPDATE pet_memory_candidates SET status = ?, updated_at = ?
                WHERE candidate_id = ?
                """,
                (status, updated_at, candidate_id),
            )

    def upsert_memory(self, memory: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """Merge a repeated topic instead of creating duplicate cards."""

        with self._connection() as connection:
            existing = connection.execute(
                """
                SELECT * FROM pet_memories
                WHERE user_id = ? AND category = ? AND normalized_title = ?
                """,
                (memory["user_id"], memory["category"], memory["normalized_title"]),
            ).fetchone()
            created = existing is None
            memory_id = memory["memory_id"] if created else existing["memory_id"]
            created_at = memory["created_at"] if created else existing["created_at"]
            connection.execute(
                """
                INSERT INTO pet_memories (
                    memory_id, user_id, category, title, normalized_title,
                    summary, source_type, source_ids_json, confidence,
                    importance, privacy_level, status, pinned, created_at,
                    updated_at, last_recalled_at, expires_at, tags_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, category, normalized_title) DO UPDATE SET
                    title = excluded.title,
                    summary = excluded.summary,
                    source_type = excluded.source_type,
                    source_ids_json = excluded.source_ids_json,
                    confidence = MAX(confidence, excluded.confidence),
                    importance = MAX(importance, excluded.importance),
                    privacy_level = excluded.privacy_level,
                    status = 'active',
                    updated_at = excluded.updated_at,
                    tags_json = excluded.tags_json
                """,
                (
                    memory_id,
                    memory["user_id"],
                    memory["category"],
                    memory["title"],
                    memory["normalized_title"],
                    memory["summary"],
                    memory["source_type"],
                    json.dumps(memory.get("source_ids", []), ensure_ascii=False),
                    memory["confidence"],
                    memory["importance"],
                    memory["privacy_level"],
                    memory.get("status", "active"),
                    int(memory.get("pinned", False)),
                    created_at,
                    memory["updated_at"],
                    memory.get("last_recalled_at"),
                    memory.get("expires_at"),
                    json.dumps(memory.get("tags", []), ensure_ascii=False),
                ),
            )
            row = connection.execute(
                "SELECT * FROM pet_memories WHERE memory_id = ?", (memory_id,)
            ).fetchone()
        return self._memory_row(row), created

    def list_memories(
        self,
        user_id: str,
        *,
        query: str = "",
        category: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        clauses = ["user_id = ?", "status = 'active'"]
        values: list[Any] = [user_id]
        if category:
            clauses.append("category = ?")
            values.append(category)
        if query:
            clauses.append("(title LIKE ? OR summary LIKE ? OR tags_json LIKE ?)")
            pattern = f"%{query}%"
            values.extend((pattern, pattern, pattern))
        values.append(max(1, min(limit, 100)))
        with self._connection() as connection:
            rows = connection.execute(
                f"""
                SELECT * FROM pet_memories WHERE {" AND ".join(clauses)}
                ORDER BY pinned DESC, importance DESC, updated_at DESC LIMIT ?
                """,
                values,
            ).fetchall()
        return [self._memory_row(row) for row in rows]

    def get_memory(
        self, memory_id: str, include_deleted: bool = False
    ) -> dict[str, Any] | None:
        suffix = "" if include_deleted else " AND status = 'active'"
        with self._connection() as connection:
            row = connection.execute(
                f"SELECT * FROM pet_memories WHERE memory_id = ?{suffix}",
                (memory_id,),
            ).fetchone()
        return self._memory_row(row) if row else None

    def update_memory(
        self, memory_id: str, fields: dict[str, Any], updated_at: str
    ) -> dict[str, Any] | None:
        allowed = {
            "title",
            "normalized_title",
            "summary",
            "importance",
            "privacy_level",
            "status",
            "pinned",
            "tags_json",
        }
        assignments: list[str] = []
        values: list[Any] = []
        for key, value in fields.items():
            if key not in allowed:
                continue
            assignments.append(f"{key} = ?")
            values.append(value)
        if not assignments:
            return self.get_memory(memory_id, include_deleted=True)
        assignments.append("updated_at = ?")
        values.extend((updated_at, memory_id))
        with self._connection() as connection:
            connection.execute(
                f"UPDATE pet_memories SET {', '.join(assignments)} WHERE memory_id = ?",
                values,
            )
            row = connection.execute(
                "SELECT * FROM pet_memories WHERE memory_id = ?", (memory_id,)
            ).fetchone()
        return self._memory_row(row) if row else None

    def mark_memory_recalled(self, memory_ids: list[str], recalled_at: str) -> None:
        if not memory_ids:
            return
        placeholders = ",".join("?" for _ in memory_ids)
        with self._connection() as connection:
            connection.execute(
                f"UPDATE pet_memories SET last_recalled_at = ? WHERE memory_id IN ({placeholders})",
                [recalled_at, *memory_ids],
            )

    def audit_memory(
        self,
        audit_id: str,
        memory_id: str,
        user_id: str,
        action: str,
        metadata: dict[str, Any],
        created_at: str,
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO pet_memory_audit (
                    audit_id, memory_id, user_id, action, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_id,
                    memory_id,
                    user_id,
                    action,
                    json.dumps(metadata, ensure_ascii=False),
                    created_at,
                ),
            )

    @staticmethod
    def _candidate_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "candidate_id": row["candidate_id"],
            "user_id": row["user_id"],
            "category": row["category"],
            "title": row["title"],
            "summary": row["summary"],
            "source_type": row["source_type"],
            "source_ids": json.loads(row["source_ids_json"]),
            "confidence": row["confidence"],
            "importance": row["importance"],
            "privacy_level": row["privacy_level"],
            "sensitive": bool(row["sensitive"]),
            "status": row["status"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "tags": json.loads(row["tags_json"]),
        }

    @staticmethod
    def _memory_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "memory_id": row["memory_id"],
            "user_id": row["user_id"],
            "category": row["category"],
            "title": row["title"],
            "summary": row["summary"],
            "source_type": row["source_type"],
            "source_ids": json.loads(row["source_ids_json"]),
            "confidence": row["confidence"],
            "importance": row["importance"],
            "privacy_level": row["privacy_level"],
            "status": row["status"],
            "pinned": bool(row["pinned"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "last_recalled_at": row["last_recalled_at"],
            "expires_at": row["expires_at"],
            "tags": json.loads(row["tags_json"]),
        }

    # ------------------------------------------------------------------
    # generated artifacts / skills
    # ------------------------------------------------------------------
    def get_artifact_by_request(self, request_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM pet_artifacts WHERE request_id = ?", (request_id,)
            ).fetchone()
        return self._artifact_row(row) if row else None

    def save_artifact(
        self, artifact: dict[str, Any], event: dict[str, Any] | None = None
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO pet_artifacts (
                    artifact_id, request_id, user_id, pet_id, skill_id,
                    artifact_type, title, summary, relative_path, preview_path,
                    mime_type, created_at, source_memory_ids_json,
                    privacy_level, status, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    artifact["artifact_id"],
                    artifact["request_id"],
                    artifact["user_id"],
                    artifact["pet_id"],
                    artifact["skill_id"],
                    artifact["artifact_type"],
                    artifact["title"],
                    artifact["summary"],
                    artifact["relative_path"],
                    artifact.get("preview_path"),
                    artifact["mime_type"],
                    artifact["created_at"],
                    json.dumps(
                        artifact.get("source_memory_ids", []), ensure_ascii=False
                    ),
                    artifact["privacy_level"],
                    artifact["status"],
                    json.dumps(artifact.get("metadata", {}), ensure_ascii=False),
                ),
            )
            if event:
                connection.execute(
                    """
                    INSERT INTO pet_events (
                        event_id, request_id, user_id, event_type,
                        payload_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event["event_id"],
                        event["request_id"],
                        event["user_id"],
                        event["event_type"],
                        json.dumps(event.get("payload", {}), ensure_ascii=False),
                        event["created_at"],
                    ),
                )

    def list_artifacts(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM pet_artifacts
                WHERE user_id = ? AND status = 'ready'
                ORDER BY created_at DESC LIMIT ?
                """,
                (user_id, max(1, min(limit, 100))),
            ).fetchall()
        return [self._artifact_row(row) for row in rows]

    def rename_artifact(
        self, artifact_id: str, user_id: str, title: str
    ) -> dict[str, Any] | None:
        with self._connection() as connection:
            cursor = connection.execute(
                """
                UPDATE pet_artifacts SET title = ?
                WHERE artifact_id = ? AND user_id = ? AND status = 'ready'
                """,
                (title, artifact_id, user_id),
            )
            if not cursor.rowcount:
                return None
            row = connection.execute(
                "SELECT * FROM pet_artifacts WHERE artifact_id = ?",
                (artifact_id,),
            ).fetchone()
        return self._artifact_row(row)

    def delete_artifact(self, artifact_id: str, user_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM pet_artifacts WHERE artifact_id = ? AND user_id = ?",
                (artifact_id, user_id),
            ).fetchone()
            if row:
                connection.execute(
                    "UPDATE pet_artifacts SET status = 'deleted' WHERE artifact_id = ?",
                    (artifact_id,),
                )
        return self._artifact_row(row) if row else None

    @staticmethod
    def _artifact_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "artifact_id": row["artifact_id"],
            "request_id": row["request_id"],
            "user_id": row["user_id"],
            "pet_id": row["pet_id"],
            "skill_id": row["skill_id"],
            "artifact_type": row["artifact_type"],
            "title": row["title"],
            "summary": row["summary"],
            "relative_path": row["relative_path"],
            "preview_path": row["preview_path"],
            "mime_type": row["mime_type"],
            "created_at": row["created_at"],
            "source_memory_ids": json.loads(row["source_memory_ids_json"]),
            "privacy_level": row["privacy_level"],
            "status": row["status"],
            "metadata": json.loads(row["metadata_json"]),
        }

    # ------------------------------------------------------------------
    # world events (Phase E)
    # ------------------------------------------------------------------
    def save_world_event(
        self,
        *,
        event_id: str,
        user_id: str,
        behavior: str,
        reason: str,
        started_at: str,
        expected_end_at: str,
        payload: dict[str, Any],
    ) -> None:
        """Persist the pet's current world event so a restart can resume it."""

        with self._connection() as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO pet_world_events (
                    event_id, user_id, behavior, reason,
                    started_at, expected_end_at, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    user_id,
                    behavior,
                    reason,
                    started_at,
                    expected_end_at,
                    json.dumps(payload, ensure_ascii=False),
                ),
            )

    def get_latest_world_event(self, user_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT * FROM pet_world_events
                WHERE user_id = ?
                ORDER BY started_at DESC, rowid DESC
                LIMIT 1
                """,
                (user_id,),
            ).fetchone()
        if row is None:
            return None
        payload = json.loads(row["payload_json"])
        return {
            "event_id": row["event_id"],
            "user_id": row["user_id"],
            "behavior": row["behavior"],
            "reason": row["reason"],
            "started_at": row["started_at"],
            "expected_end_at": row["expected_end_at"],
            "day_phase": payload.get("day_phase", "day"),
            "note": payload.get("note", ""),
            "interactions": payload.get("interactions", []),
        }

    @staticmethod
    def _state_values(state: PetState) -> tuple[Any, ...]:
        return (
            state.user_id,
            state.hunger,
            state.energy,
            state.health,
            state.mood,
            state.cleanliness,
            state.intimacy,
            state.location,
            state.activity,
            state.level,
            state.experience,
            state.maturity,
            state.last_updated_at.isoformat(),
        )

    @staticmethod
    def _upsert_state(connection: sqlite3.Connection, values: tuple[Any, ...]) -> None:
        connection.execute(
            """
            INSERT INTO pet_state (
                user_id, hunger, energy, health, mood, cleanliness,
                intimacy, location, activity, level, experience,
                maturity, last_updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                hunger = excluded.hunger,
                energy = excluded.energy,
                health = excluded.health,
                mood = excluded.mood,
                cleanliness = excluded.cleanliness,
                intimacy = excluded.intimacy,
                location = excluded.location,
                activity = excluded.activity,
                level = excluded.level,
                experience = excluded.experience,
                maturity = excluded.maturity,
                last_updated_at = excluded.last_updated_at
            """,
            values,
        )
