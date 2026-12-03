"""Matchday locks the server has observed (`observed_round_locks`): one document per season and round.

Written by the API (idempotent upsert) the first time it computes a window after a matchday's lock and
before the matchday is confirmed complete, so no scheduled job is involved. Its only purpose is fail-closed detection of a schedule that moves a
matchday's lock into the future after it already passed (services/round_entries.py). The first observed
lock time is kept; later observations never change it.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pymongo import ASCENDING, IndexModel
from pymongo.errors import DuplicateKeyError

OBSERVED = "observed_round_locks"
OBSERVED_INDEXES = [IndexModel([("season_id", ASCENDING), ("round_id", ASCENDING)], unique=True, name="season_round_unique")]


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class ObservedLocks:
    def __init__(self, db: Any):
        self._locks = db[OBSERVED]
        self.indexes_ready = True  # set False by the API dependency when index creation failed

    async def ensure_indexes(self) -> None:
        await self._locks.create_indexes(OBSERVED_INDEXES)

    async def observed(self, season_id: int) -> dict[int, datetime]:
        docs = await self._locks.find({"season_id": season_id}).to_list()
        return {d["round_id"]: _utc(d["locks_at"]) for d in docs}

    async def record(self, season_id: int, round_id: int, locks_at: datetime, now: datetime) -> None:
        try:
            await self._locks.find_one_and_update(
                {"season_id": season_id, "round_id": round_id},
                {"$setOnInsert": {"locks_at": locks_at, "observed_at": now}}, upsert=True)
        except DuplicateKeyError:
            pass  # a concurrent request recorded it first: the first observation is kept
