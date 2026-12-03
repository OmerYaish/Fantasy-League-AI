"""Immutable matchday squad snapshots (`squad_locks`) and per-round lock state (`matchday_locks`).

squad_locks: one document per user per season per round: the user's squad exactly as committed before
that matchday's lock. Created once (insert only, unique index) and never updated or deleted by the app.

matchday_locks: one document per season per round recording the lock job's progress. `status` is
"pending" until every eligible team of the season has a snapshot, then "complete" (never reverts).
Squad saving stays closed after a tracked lock until its record is complete, so a lock job that did not
run or crashed half-way can never let post-deadline edits leak into a snapshot.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pymongo import ASCENDING, DESCENDING, IndexModel, ReturnDocument
from pymongo.errors import DuplicateKeyError

SNAPSHOTS = "squad_locks"
ROUND_LOCKS = "matchday_locks"
SNAPSHOT_INDEXES = [
    IndexModel([("user_id", ASCENDING), ("season_id", ASCENDING), ("round_id", ASCENDING)], unique=True,
               name="user_season_round_unique"),
    IndexModel([("user_id", ASCENDING), ("season_id", ASCENDING), ("locked_at", DESCENDING)], name="user_season_locked_at"),
]
ROUND_LOCK_INDEXES = [IndexModel([("season_id", ASCENDING), ("round_id", ASCENDING)], unique=True, name="season_round_unique")]


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


@dataclass(frozen=True)
class Snapshot:
    season_id: int
    round_id: int
    round_index: int | None
    squad: dict[str, Any]
    team_version: int
    locked_at: datetime
    baseline_round_id: int | None
    transfers_used: int | None  # None: the user's first locked squad (initial creation, nothing to count)
    created_at: datetime

    @staticmethod
    def from_doc(doc: dict[str, Any]) -> Snapshot:
        return Snapshot(doc["season_id"], doc["round_id"], doc.get("round_index"), doc["squad"], doc["team_version"],
                        _utc(doc["locked_at"]), doc.get("baseline_round_id"), doc.get("transfers_used"),
                        _utc(doc["created_at"]))

    def as_dict(self) -> dict[str, Any]:
        return {"season_id": self.season_id, "round_id": self.round_id, "round_index": self.round_index,
                "squad": self.squad, "locked_at": self.locked_at.isoformat(), "baseline_round_id": self.baseline_round_id,
                "transfers_used": self.transfers_used}


@dataclass(frozen=True)
class RoundLock:
    season_id: int
    round_id: int
    status: str  # "pending" | "complete"
    locks_at: datetime
    completed_at: datetime | None

    @staticmethod
    def from_doc(doc: dict[str, Any]) -> RoundLock:
        return RoundLock(doc["season_id"], doc["round_id"], doc["status"], _utc(doc["locks_at"]), _utc(doc.get("completed_at")))


class LockStore:
    def __init__(self, db: Any):
        self._db = db
        self._snapshots = db[SNAPSHOTS]
        self._rounds = db[ROUND_LOCKS]

    async def server_time(self) -> datetime:
        """The MongoDB server's clock: the same clock ($$NOW) that decides whether a save beat a deadline."""
        reply = await self._db.command("hello")
        return _utc(reply["localTime"])

    async def ensure_indexes(self) -> None:
        await self._snapshots.create_indexes(SNAPSHOT_INDEXES)
        await self._rounds.create_indexes(ROUND_LOCK_INDEXES)

    # --- snapshots ------------------------------------------------------------------------------------
    async def snapshot(self, user_id: Any, season_id: int, round_id: int) -> Snapshot | None:
        doc = await self._snapshots.find_one({"user_id": user_id, "season_id": season_id, "round_id": round_id})
        return None if doc is None else Snapshot.from_doc(doc)

    async def latest_snapshot(self, user_id: Any, season_id: int, before: datetime | None = None) -> Snapshot | None:
        """The user's most recent locked squad (optionally only those locked strictly before `before`)."""
        query: dict[str, Any] = {"user_id": user_id, "season_id": season_id}
        if before is not None:
            query["locked_at"] = {"$lt": before}
        doc = await self._snapshots.find_one(query, sort=[("locked_at", DESCENDING)])
        return None if doc is None else Snapshot.from_doc(doc)

    async def user_snapshots(self, user_id: Any, season_id: int) -> list[Snapshot]:
        docs = await self._snapshots.find({"user_id": user_id, "season_id": season_id}, sort=[("locked_at", ASCENDING)]).to_list()
        return [Snapshot.from_doc(d) for d in docs]

    async def insert_snapshot(self, doc: dict[str, Any]) -> bool:
        """Insert once. False when a snapshot for this user and round already exists (a retry or a concurrent
        job): the existing one is kept untouched."""
        try:
            await self._snapshots.insert_one(doc)
        except DuplicateKeyError:
            return False
        return True

    # --- per-round lock state -------------------------------------------------------------------------
    async def round_locks(self, season_id: int) -> dict[int, RoundLock]:
        docs = await self._rounds.find({"season_id": season_id}).to_list()
        return {d["round_id"]: RoundLock.from_doc(d) for d in docs}

    async def begin_round(self, season_id: int, round_id: int, locks_at: datetime, now: datetime) -> RoundLock:
        doc = await self._rounds.find_one_and_update(
            {"season_id": season_id, "round_id": round_id},
            {"$setOnInsert": {"status": "pending", "locks_at": locks_at, "created_at": now},
             "$set": {"last_attempt_at": now}},
            upsert=True, return_document=ReturnDocument.AFTER)
        return RoundLock.from_doc(doc)

    async def complete_round(self, season_id: int, round_id: int, now: datetime, counts: dict[str, int]) -> None:
        await self._rounds.update_one({"season_id": season_id, "round_id": round_id, "status": "pending"},
                                      {"$set": {"status": "complete", "completed_at": now, "counts": counts}})
