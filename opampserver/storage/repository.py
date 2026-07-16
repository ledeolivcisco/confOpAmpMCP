import asyncio
import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

import aiosqlite

_SCHEMA_PATH = os.path.join(os.path.dirname(__file__), "schema.sql")


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class AgentRecord:
    instance_uid: str
    agent_description: Optional[dict] = None
    capabilities: int = 0
    last_sequence_num: int = 0
    health: Optional[dict] = None
    effective_config: Optional[dict] = None
    remote_config_status: Optional[dict] = None
    first_seen_at: str = field(default_factory=_utcnow)
    last_seen_at: str = field(default_factory=_utcnow)

    @classmethod
    def from_row(cls, row: aiosqlite.Row) -> "AgentRecord":
        def _load(col: str) -> Optional[dict]:
            raw = row[col]
            return json.loads(raw) if raw else None

        return cls(
            instance_uid=row["instance_uid"],
            agent_description=_load("agent_description"),
            capabilities=row["capabilities"] or 0,
            last_sequence_num=row["last_sequence_num"] or 0,
            health=_load("health"),
            effective_config=_load("effective_config"),
            remote_config_status=_load("remote_config_status"),
            first_seen_at=row["first_seen_at"],
            last_seen_at=row["last_seen_at"],
        )


class Repository:
    """Async SQLite-backed store for agent state and per-instance config overrides.

    A single aiosqlite connection is reused for the process lifetime; aiosqlite
    serializes operations onto one background thread, so a lock is only needed to
    make read-modify-write sequences (merge-then-upsert) atomic across concurrent
    messages for the *same* agent.
    """

    def __init__(self, db_path: str):
        self._db_path = db_path
        self._conn: Optional[aiosqlite.Connection] = None
        self._locks: dict[str, asyncio.Lock] = {}

    async def connect(self) -> None:
        self._conn = await aiosqlite.connect(self._db_path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL;")
        with open(_SCHEMA_PATH) as f:
            await self._conn.executescript(f.read())
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    def _lock_for(self, instance_uid: str) -> asyncio.Lock:
        lock = self._locks.get(instance_uid)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[instance_uid] = lock
        return lock

    async def get_agent(self, instance_uid: str) -> Optional[AgentRecord]:
        assert self._conn is not None
        cursor = await self._conn.execute(
            "SELECT * FROM agents WHERE instance_uid = ?", (instance_uid,)
        )
        row = await cursor.fetchone()
        return AgentRecord.from_row(row) if row else None

    async def list_agents(self) -> list[AgentRecord]:
        assert self._conn is not None
        cursor = await self._conn.execute("SELECT * FROM agents ORDER BY last_seen_at DESC")
        rows = await cursor.fetchall()
        return [AgentRecord.from_row(row) for row in rows]

    async def upsert_agent_fields(self, instance_uid: str, **fields: Any) -> AgentRecord:
        """Merge `fields` into the stored record for `instance_uid`, creating it if absent.

        Only keys actually passed in `fields` are updated — callers should omit fields
        the agent didn't report so previously known values aren't clobbered, per OpAMP's
        status-compression semantics (agents omit unchanged sub-messages).
        """
        assert self._conn is not None
        async with self._lock_for(instance_uid):
            existing = await self.get_agent(instance_uid)
            now = _utcnow()
            if existing is None:
                existing = AgentRecord(instance_uid=instance_uid, first_seen_at=now)

            for key, value in fields.items():
                setattr(existing, key, value)
            existing.last_seen_at = now

            await self._conn.execute(
                """
                INSERT INTO agents (
                    instance_uid, agent_description, capabilities, last_sequence_num,
                    health, effective_config, remote_config_status, first_seen_at, last_seen_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(instance_uid) DO UPDATE SET
                    agent_description=excluded.agent_description,
                    capabilities=excluded.capabilities,
                    last_sequence_num=excluded.last_sequence_num,
                    health=excluded.health,
                    effective_config=excluded.effective_config,
                    remote_config_status=excluded.remote_config_status,
                    last_seen_at=excluded.last_seen_at
                """,
                (
                    existing.instance_uid,
                    json.dumps(existing.agent_description) if existing.agent_description else None,
                    existing.capabilities,
                    existing.last_sequence_num,
                    json.dumps(existing.health) if existing.health else None,
                    json.dumps(existing.effective_config) if existing.effective_config else None,
                    json.dumps(existing.remote_config_status) if existing.remote_config_status else None,
                    existing.first_seen_at,
                    existing.last_seen_at,
                ),
            )
            await self._conn.commit()
            return existing

    async def get_config_override(self, instance_uid: str) -> Optional[dict]:
        assert self._conn is not None
        cursor = await self._conn.execute(
            "SELECT config_map FROM agent_configs WHERE instance_uid = ?", (instance_uid,)
        )
        row = await cursor.fetchone()
        return json.loads(row["config_map"]) if row else None

    async def set_config_override(self, instance_uid: str, config_map: dict) -> None:
        assert self._conn is not None
        await self._conn.execute(
            """
            INSERT INTO agent_configs (instance_uid, config_map, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(instance_uid) DO UPDATE SET
                config_map=excluded.config_map,
                updated_at=excluded.updated_at
            """,
            (instance_uid, json.dumps(config_map), _utcnow()),
        )
        await self._conn.commit()

    async def delete_config_override(self, instance_uid: str) -> None:
        assert self._conn is not None
        await self._conn.execute(
            "DELETE FROM agent_configs WHERE instance_uid = ?", (instance_uid,)
        )
        await self._conn.commit()
