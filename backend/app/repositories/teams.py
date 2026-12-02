"""Saved fantasy teams: one document per user per season (`fantasy_teams`).

Ownership is the stable MongoDB user id from Google sign-in (`users._id`), never an email or anything the
client sends. Only the last saved squad is stored (no working drafts) and only player ids: prices, clubs
and positions stay in the player records.

Writes are atomic. Creating relies on the unique (user_id, season_id) index, so two concurrent first saves
cannot both succeed. Updating matches the expected `version` in the same operation that writes the next
one (compare-and-set), so a stale tab or device can never overwrite a newer save.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pymongo import ASCENDING, IndexModel, ReturnDocument
from pymongo.errors import DuplicateKeyError

TEAMS = "fantasy_teams"
TEAM_INDEXES = [IndexModel([("user_id", ASCENDING), ("season_id", ASCENDING)], unique=True, name="user_season_unique")]


class TeamVersionConflict(Exception):
    """The stored team is not the version the client last saw (or already exists on create)."""


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


@dataclass(frozen=True)
class TeamRecord:
    season_id: int
    name: str | None
    squad: dict[str, Any]
    version: int
    created_at: datetime
    updated_at: datetime

    @staticmethod
    def from_doc(doc: dict[str, Any]) -> TeamRecord:
        return TeamRecord(doc["season_id"], doc.get("name"), doc["squad"], doc["version"],
                          _utc(doc["created_at"]), _utc(doc["updated_at"]))


class TeamStore:
    def __init__(self, db: Any):
        self._teams = db[TEAMS]

    async def ensure_indexes(self) -> None:
        await self._teams.create_indexes(TEAM_INDEXES)

    async def get(self, user_id: Any, season_id: int) -> TeamRecord | None:
        doc = await self._teams.find_one({"user_id": user_id, "season_id": season_id})
        return None if doc is None else TeamRecord.from_doc(doc)

    async def create(self, user_id: Any, season_id: int, squad: dict[str, Any], name: str | None, now: datetime) -> TeamRecord:
        doc = {"user_id": user_id, "season_id": season_id, "name": name, "squad": squad, "version": 1,
               "created_at": now, "updated_at": now}
        try:
            await self._teams.insert_one(doc)
        except DuplicateKeyError as exc:
            raise TeamVersionConflict("a team already exists for this user and season") from exc
        return TeamRecord.from_doc(doc)

    async def update(self, user_id: Any, season_id: int, expected_version: int, squad: dict[str, Any],
                     name: str | None, now: datetime) -> TeamRecord:
        changes: dict[str, Any] = {"squad": squad, "version": expected_version + 1, "updated_at": now}
        if name is not None:
            changes["name"] = name
        doc = await self._teams.find_one_and_update(
            {"user_id": user_id, "season_id": season_id, "version": expected_version},
            {"$set": changes}, return_document=ReturnDocument.AFTER)
        if doc is None:
            raise TeamVersionConflict("the team changed since it was loaded")
        return TeamRecord.from_doc(doc)
