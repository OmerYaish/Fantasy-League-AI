"""Saved fantasy teams: one document per user per season (`fantasy_teams`).

Ownership is the stable MongoDB user id from Google sign-in (`users._id`), never an email or anything the
client sends. Only the last saved squad is stored (no working drafts) and only player ids: prices, clubs
and positions stay in the player records.

Writes are atomic. Creating relies on the unique (user_id, season_id) index, so two concurrent first saves
cannot both succeed. Updating matches the expected `version` in the same operation that writes the next
one (compare-and-set), so a stale tab or device can never overwrite a newer save.

Matchday locks (Step 17D) add two conditions to every save, evaluated by MongoDB inside the same atomic
write:
- deadline guard: the write only applies while the DATABASE clock ($$NOW) is before the deadline the
  request was admitted for, so a save that started before the lock but reaches the database after it is
  refused instead of committed;
- lock fence: the matchday lock job marks a team `fenced_round_id = R` (compare-and-set on its version)
  before snapshotting it, and a save admitted for round R's window never matches a fenced team.
`committed_at` is stamped from the database clock in the same write, so the lock job can tell exactly
whether a squad was committed before the deadline.

A first save is two steps, neither of which can expose a squad committed after the deadline:
1. reserve: an idempotent upsert of an empty placeholder (`version: 0`, no squad). Placeholders are never
   returned to users, never counted as teams and never snapshotted;
2. activate: one conditional write that turns the placeholder into version 1, subject to the same
   database-clock deadline guard as an update.
A refused activation leaves only the invisible placeholder (no compensating delete), which a later first
save simply activates.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pymongo import ASCENDING, IndexModel, ReturnDocument
from pymongo.errors import DuplicateKeyError

TEAMS = "fantasy_teams"
SAVED = {"version": {"$gt": 0}}  # a saved team; version 0 is an unactivated first-save placeholder
TEAM_INDEXES = [IndexModel([("user_id", ASCENDING), ("season_id", ASCENDING)], unique=True, name="user_season_unique")]


class TeamVersionConflict(Exception):
    """The stored team is not the version the client last saw (or already exists on create)."""


class TeamWriteRefused(Exception):
    """The write reached the database after the deadline, or the team is already fenced for the lock."""


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


@dataclass(frozen=True)
class TeamRecord:
    season_id: int
    name: str | None
    squad: dict[str, Any]
    version: int
    created_at: datetime
    updated_at: datetime
    committed_at: datetime | None = None  # database clock of the last write (None for teams saved before 17D)

    @property
    def last_write(self) -> datetime:
        """When the current squad was written: the database stamp, else the request time of older saves."""
        return self.committed_at or self.updated_at

    @staticmethod
    def from_doc(doc: dict[str, Any]) -> TeamRecord:
        return TeamRecord(doc["season_id"], doc.get("name"), doc["squad"], doc["version"],
                          _utc(doc["created_at"]), _utc(doc["updated_at"]), _utc(doc.get("committed_at")))


def _deadline_guard(deadline: datetime) -> dict[str, Any]:
    return {"$expr": {"$lt": ["$$NOW", deadline]}}


class TeamStore:
    def __init__(self, db: Any):
        self._teams = db[TEAMS]

    async def ensure_indexes(self) -> None:
        await self._teams.create_indexes(TEAM_INDEXES)

    async def get(self, user_id: Any, season_id: int) -> TeamRecord | None:
        doc = await self._teams.find_one({"user_id": user_id, "season_id": season_id, **SAVED})
        return None if doc is None else TeamRecord.from_doc(doc)

    async def earliest_created_at(self, season_id: int) -> datetime | None:
        doc = await self._teams.find_one({"season_id": season_id, **SAVED}, sort=[("created_at", ASCENDING)])
        return None if doc is None else _utc(doc["created_at"])

    async def create(self, user_id: Any, season_id: int, squad: dict[str, Any], name: str | None, now: datetime,
                     deadline: datetime | None = None) -> TeamRecord:
        """Save the user's first team: reserve an invisible placeholder, then activate it in one write that
        only applies while the database clock is before `deadline` (TeamWriteRefused otherwise)."""
        key = {"user_id": user_id, "season_id": season_id}
        try:
            await self._teams.find_one_and_update(
                key, {"$setOnInsert": {"version": 0, "squad": None, "name": None, "created_at": now, "updated_at": now}},
                upsert=True)
        except DuplicateKeyError:
            pass  # a concurrent first save reserved it: the activation below decides
        query: dict[str, Any] = {**key, "version": 0}
        if deadline is not None:
            query.update(_deadline_guard(deadline))
        fields = {"name": {"$literal": name}, "squad": {"$literal": squad}, "version": 1,
                  "created_at": now, "updated_at": now, "committed_at": "$$NOW"}
        doc = await self._teams.find_one_and_update(query, [{"$set": fields}], return_document=ReturnDocument.AFTER)
        if doc is not None:
            return TeamRecord.from_doc(doc)
        current = await self._teams.find_one(key)
        if current is not None and current.get("version") == 0 and deadline is not None:
            raise TeamWriteRefused("the first save reached the database after the deadline")
        raise TeamVersionConflict("a team already exists for this user and season")

    async def update(self, user_id: Any, season_id: int, expected_version: int, squad: dict[str, Any],
                     name: str | None, now: datetime, deadline: datetime | None = None,
                     window_round_id: int | None = None) -> TeamRecord:
        changes: dict[str, Any] = {"squad": {"$literal": squad}, "version": expected_version + 1, "updated_at": now,
                                   "committed_at": "$$NOW"}
        if name is not None:
            changes["name"] = {"$literal": name}
        query: dict[str, Any] = {"user_id": user_id, "season_id": season_id, "version": expected_version}
        if deadline is not None:
            query.update(_deadline_guard(deadline))
        if window_round_id is not None:
            query["fenced_round_id"] = {"$ne": window_round_id}
        doc = await self._teams.find_one_and_update(query, [{"$set": changes}], return_document=ReturnDocument.AFTER)
        if doc is None:
            current = await self.get(user_id, season_id)
            if current is not None and current.version == expected_version and (deadline is not None or window_round_id is not None):
                raise TeamWriteRefused("the deadline passed or the team is fenced for the matchday lock")
            raise TeamVersionConflict("the team changed since it was loaded")
        return TeamRecord.from_doc(doc)

    # --- used by the matchday lock job only ---------------------------------------------------------------
    async def season_team_docs(self, season_id: int) -> list[dict[str, Any]]:
        return await self._teams.find({"season_id": season_id, **SAVED}, sort=[("_id", ASCENDING)]).to_list()

    async def team_doc(self, team_id: Any) -> dict[str, Any] | None:
        return await self._teams.find_one({"_id": team_id})

    async def fence(self, team_id: Any, version: int, round_id: int) -> dict[str, Any] | None:
        """Compare-and-set: mark the team as captured for `round_id` at exactly `version`. None when the team
        changed (re-read and retry) or is already fenced for this round."""
        return await self._teams.find_one_and_update(
            {"_id": team_id, "version": version, "fenced_round_id": {"$ne": round_id}},
            {"$set": {"fenced_round_id": round_id, "fenced_version": version}}, return_document=ReturnDocument.AFTER)
