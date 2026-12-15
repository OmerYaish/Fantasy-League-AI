"""Saved fantasy teams: one document per user per season (`fantasy_teams`).

Ownership is the stable MongoDB user id from Google sign-in (`users._id`), never an email or anything the
client sends. Only player ids are stored (no working drafts): prices, clubs and positions stay in the player
records.

Writes are atomic. Creating relies on the unique (user_id, season_id) index, so two concurrent first saves
cannot both succeed. Updating matches the expected `version` in the same operation that writes the next
one (compare-and-set), so a stale tab or device can never overwrite a newer save.

Per-round entries (Step 17D.5). `rounds.<round_id>` is the squad that applies to that matchday:
    {"squad", "version", "committed_at", "deadline", "source"}
Every save writes the current squad AND the entry of the matchday its window belongs to, in one atomic
write, so no separate snapshot job exists. MongoDB evaluates two guards inside that same write:
- deadline guard: the database clock ($$NOW) is before the deadline the request was admitted for, so a save
  that started before the lock but reaches the database after it is refused instead of committed;
- entry guard: an existing entry for that round may only be replaced while $$NOW is before the deadline
  recorded IN that entry. Once an entry's own deadline has passed it can never be rewritten, whatever the
  schedule says later (a match moved after the lock cannot reopen it).
`committed_at` (team and entry) is stamped from the database clock in the same write. A matchday without
an entry uses the latest earlier eligible entry (services/round_entries.py); nothing is ever written for a
round whose deadline has passed.

A first save is two steps, neither of which can expose a squad committed after the deadline:
1. reserve: an idempotent upsert of an empty placeholder (`version: 0`, no squad, no entries). Placeholders
   are never returned to users or counted as teams;
2. activate: one conditional write that turns the placeholder into version 1 with its first entry, under
   the same guards as an update.
A refused activation leaves only the invisible placeholder (no compensating delete), which a later first
save simply activates.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from pymongo import ASCENDING, IndexModel, ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.services.team_names import saved_team_name, validate_team_name

TEAMS = "fantasy_teams"
SAVED = {"version": {"$gt": 0}}  # a saved team; version 0 is an unactivated first-save placeholder
TEAM_INDEXES = [IndexModel([("user_id", ASCENDING), ("season_id", ASCENDING)], unique=True, name="user_season_unique")]


class TeamVersionConflict(Exception):
    """The stored team is not the version the client last saw (or already exists on create)."""


class TeamWriteRefused(Exception):
    """The write reached the database after the deadline, or the round's entry is already locked."""


class TeamNameLocked(Exception):
    """A permanent name has already been saved."""


class TeamNotFound(Exception):
    """The owner has no saved team in this season."""


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


@dataclass(frozen=True)
class RoundEntry:
    """The squad saved for one matchday, written atomically with the team (never by a separate job)."""
    round_id: int
    squad: dict[str, Any]
    version: int
    committed_at: datetime  # database clock of the save (migration: the original save time)
    deadline: datetime | None  # the lock the save was admitted for; the entry is immutable after it
    source: str  # "save" | "migration"

    @staticmethod
    def from_doc(round_id: int, doc: dict[str, Any]) -> RoundEntry:
        return RoundEntry(round_id, doc["squad"], doc["version"], _utc(doc["committed_at"]), _utc(doc.get("deadline")),
                          doc.get("source", "save"))


@dataclass(frozen=True)
class TeamRecord:
    season_id: int
    name: str | None
    squad: dict[str, Any]
    version: int
    created_at: datetime
    updated_at: datetime
    committed_at: datetime | None = None  # database clock of the last write (None for teams saved before 17D)
    rounds: dict[int, RoundEntry] = field(default_factory=dict)

    @property
    def last_write(self) -> datetime:
        """When the current squad was written: the database stamp, else the request time of older saves."""
        return self.committed_at or self.updated_at

    @staticmethod
    def from_doc(doc: dict[str, Any]) -> TeamRecord:
        rounds = {int(k): RoundEntry.from_doc(int(k), v) for k, v in (doc.get("rounds") or {}).items()}
        return TeamRecord(doc["season_id"], doc.get("name"), doc["squad"], doc["version"],
                          _utc(doc["created_at"]), _utc(doc["updated_at"]), _utc(doc.get("committed_at")), rounds)


def _entry(round_id: int) -> dict[str, Any]:
    """The stored entry of `round_id` as an aggregation expression ("missing" when there is none)."""
    return {"$getField": {"field": str(round_id), "input": {"$ifNull": ["$rounds", {}]}}}


def _write_guard(deadline: datetime, round_id: int) -> dict[str, Any]:
    """Deadline guard and entry guard, evaluated by MongoDB inside the write (see module docstring)."""
    entry = _entry(round_id)
    return {"$expr": {"$and": [
        {"$lt": ["$$NOW", deadline]},
        {"$or": [{"$eq": [{"$type": entry}, "missing"]},
                 {"$lt": ["$$NOW", {"$getField": {"field": "deadline", "input": entry}}]}]},
    ]}}


def _with_entry(round_id: int, entry: dict[str, Any]) -> dict[str, Any]:
    """`rounds` with one entry set, other rounds untouched (no dotted paths: round ids are field names)."""
    return {"$mergeObjects": [{"$ifNull": ["$rounds", {}]}, {str(round_id): entry}]}


def _require(deadline: datetime | None, round_id: int | None) -> None:
    if deadline is None or round_id is None:
        raise ValueError("a save needs the matchday's deadline and round id (fail closed)")


class TeamStore:
    def __init__(self, db: Any):
        self._teams = db[TEAMS]

    async def ensure_indexes(self) -> None:
        await self._teams.create_indexes(TEAM_INDEXES)

    async def get(self, user_id: Any, season_id: int) -> TeamRecord | None:
        doc = await self._teams.find_one({"user_id": user_id, "season_id": season_id, **SAVED})
        return None if doc is None else TeamRecord.from_doc(doc)

    async def create(self, user_id: Any, season_id: int, squad: dict[str, Any], name: str | None, now: datetime, *,
                     deadline: datetime | None, round_id: int | None) -> TeamRecord:
        """Save the user's first team: reserve an invisible placeholder, then activate it (with its first
        round entry) in one guarded write. TeamWriteRefused when the deadline passed."""
        _require(deadline, round_id)
        key = {"user_id": user_id, "season_id": season_id}
        try:
            await self._teams.find_one_and_update(
                key, {"$setOnInsert": {"version": 0, "squad": None, "name": None, "created_at": now, "updated_at": now}},
                upsert=True)
        except DuplicateKeyError:
            pass  # a concurrent first save reserved it: the activation below decides
        query = {**key, "version": 0, **_write_guard(deadline, round_id)}
        fields = {"name": {"$literal": name}, "squad": {"$literal": squad}, "version": 1,
                  "created_at": now, "updated_at": now, "committed_at": "$$NOW",
                  "rounds": _with_entry(round_id, self._entry_fields(squad, 1, deadline))}
        doc = await self._teams.find_one_and_update(query, [{"$set": fields}], return_document=ReturnDocument.AFTER)
        if doc is not None:
            return TeamRecord.from_doc(doc)
        current = await self._teams.find_one(key)
        if current is not None and current.get("version") == 0:
            raise TeamWriteRefused("the first save reached the database after the deadline")
        raise TeamVersionConflict("a team already exists for this user and season")

    async def update(self, user_id: Any, season_id: int, expected_version: int, squad: dict[str, Any],
                     name: str | None, now: datetime, *, deadline: datetime | None, round_id: int | None) -> TeamRecord:
        if name is not None:
            raise TeamNameLocked("squad updates cannot change team names")
        _require(deadline, round_id)
        version = expected_version + 1
        changes: dict[str, Any] = {"squad": {"$literal": squad}, "version": version, "updated_at": now,
                                   "committed_at": "$$NOW",
                                   "rounds": _with_entry(round_id, self._entry_fields(squad, version, deadline))}
        query = {"user_id": user_id, "season_id": season_id, "version": expected_version, **_write_guard(deadline, round_id)}
        doc = await self._teams.find_one_and_update(query, [{"$set": changes}], return_document=ReturnDocument.AFTER)
        if doc is None:
            current = await self.get(user_id, season_id)
            if current is not None and current.version == expected_version:
                raise TeamWriteRefused("the deadline passed or the round's entry is already locked")
            raise TeamVersionConflict("the team changed since it was loaded")
        return TeamRecord.from_doc(doc)

    async def set_name_once(self, user_id: Any, season_id: int, name: str) -> TeamRecord:
        name = validate_team_name(name)
        key = {"user_id": user_id, "season_id": season_id, **SAVED}
        current = await self._teams.find_one(key)
        if current is None:
            raise TeamNotFound("no saved team for this owner and season")
        if saved_team_name(current.get("name")) is not None:
            raise TeamNameLocked("the team already has a permanent name")
        # Match the exact unnamed value we read: concurrent naming can have only one winner.
        doc = await self._teams.find_one_and_update(
            {**key, "name": current.get("name")}, {"$set": {"name": name}},
            return_document=ReturnDocument.AFTER)
        if doc is None:
            raise TeamNameLocked("the name was saved by another request")
        return TeamRecord.from_doc(doc)

    @staticmethod
    def _entry_fields(squad: dict[str, Any], version: int, deadline: datetime) -> dict[str, Any]:
        return {"squad": {"$literal": squad}, "version": version, "committed_at": "$$NOW", "deadline": deadline,
                "source": "save"}

    # --- migration (Step 17D.5): entries for teams saved before per-round entries existed ------------------
    async def season_team_docs(self, season_id: int) -> list[dict[str, Any]]:
        return await self._teams.find({"season_id": season_id, **SAVED}, sort=[("_id", ASCENDING)]).to_list()

    async def add_migrated_entry(self, team_id: Any, version: int, round_id: int, squad: dict[str, Any],
                                 committed_at: datetime, deadline: datetime) -> bool:
        """Record the team's current squad as its entry for `round_id`, only if the team is still exactly at
        `version` with exactly `squad`, has no entry for that round and the database clock is before the
        round's deadline. The current squad, version and timestamps are never touched. False when any
        condition fails."""
        query = {"_id": team_id, "version": version, "$expr": {"$and": [
            {"$lt": ["$$NOW", deadline]}, {"$eq": [{"$type": _entry(round_id)}, "missing"]},
            {"$eq": ["$squad", {"$literal": squad}]}]}}  # the very squad that was planned, as stored
        entry = {"squad": {"$literal": squad}, "version": version, "committed_at": committed_at, "deadline": deadline,
                 "source": "migration", "migrated_at": "$$NOW"}
        doc = await self._teams.find_one_and_update(query, [{"$set": {"rounds": _with_entry(round_id, entry)}}],
                                                    return_document=ReturnDocument.AFTER)
        return doc is not None
