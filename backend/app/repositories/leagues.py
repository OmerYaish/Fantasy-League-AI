"""Private league membership. Only these two collections are written.

Membership changes share a transactional write to the league's revision/counter, so joining cannot race
closure or leave an orphan membership. Index initialization is mutation-only; reads never initialize data.
"""
from __future__ import annotations

import secrets
from datetime import datetime
from typing import Any, Awaitable, Callable, TypeVar

from bson import ObjectId
from pymongo import ASCENDING, IndexModel, ReadPreference
from pymongo.errors import DuplicateKeyError, OperationFailure
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

from app.repositories.teams import SAVED, TEAMS

LEAGUES = "private_leagues"
MEMBERSHIPS = "league_memberships"
CODE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_LENGTH = 12
INDEXES = {
    LEAGUES: [
        IndexModel([("invite_code", ASCENDING)], unique=True, name="invite_code_unique"),
        IndexModel([("owner_id", ASCENDING), ("season_id", ASCENDING), ("create_request_id", ASCENDING)],
                   unique=True, name="owner_season_request_unique"),
    ],
    MEMBERSHIPS: [
        IndexModel([("league_id", ASCENDING), ("user_id", ASCENDING)], unique=True, name="league_user_unique"),
        IndexModel([("user_id", ASCENDING), ("season_id", ASCENDING), ("state", ASCENDING)], name="user_season_state"),
        IndexModel([("league_id", ASCENDING), ("state", ASCENDING), ("_id", ASCENDING)], name="league_state"),
    ],
}
T = TypeVar("T")


class LeagueError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def object_id(value: str) -> ObjectId:
    if not ObjectId.is_valid(value):
        raise LeagueError("league_not_found")
    return ObjectId(value)


class LeagueStore:
    def __init__(self, db: Any):
        self.db = db
        self.leagues = db[LEAGUES]
        self.members = db[MEMBERSHIPS]

    async def ensure_indexes(self) -> None:
        for collection, indexes in INDEXES.items():
            await self.db[collection].create_indexes(indexes)

    async def transaction(self, callback: Callable[[Any], Awaitable[T]]) -> T:
        try:
            async with self.db.client.start_session() as session:
                return await session.with_transaction(callback, read_concern=ReadConcern("snapshot"),
                                                      write_concern=WriteConcern("majority"),
                                                      read_preference=ReadPreference.PRIMARY,
                                                      max_commit_time_ms=5000)
        except OperationFailure as exc:
            if exc.code in (20, 303):
                raise LeagueError("transactions_unavailable") from exc
            raise

    async def _current_season(self, season_id: int, session: Any) -> None:
        seasons = await self.db["seasons"].find({"is_current": True}, session=session).to_list()
        if len(seasons) != 1 or seasons[0]["id"] != season_id:
            raise LeagueError("season_unavailable")

    async def _saved_team(self, user_id: Any, season_id: int, session: Any) -> None:
        team = await self.db[TEAMS].find_one({"user_id": user_id, "season_id": season_id, **SAVED}, session=session)
        if team is None:
            raise LeagueError("team_required")
        if not isinstance(team.get("squad"), dict) or not team["squad"]:
            raise LeagueError("league_unavailable")

    async def authorized(self, league_id: ObjectId, user_id: Any, *, session: Any = None) -> dict[str, Any]:
        league = await self.leagues.find_one({"_id": league_id, "status": "active"}, session=session)
        if league is None or await self.members.find_one(
                {"league_id": league_id, "season_id": league["season_id"], "user_id": user_id, "state": "active"},
                session=session) is None:
            raise LeagueError("league_not_found")
        return league

    async def roster(self, league: dict[str, Any], *, session: Any = None) -> list[dict[str, Any]]:
        return await self.members.find({"league_id": league["_id"], "season_id": league["season_id"],
                                        "state": "active"}, session=session, sort=[("_id", ASCENDING)]).to_list()

    async def mine(self, user_id: Any, season_id: int) -> list[dict[str, Any]]:
        memberships = await self.members.find({"user_id": user_id, "season_id": season_id, "state": "active"}).to_list()
        return await self.leagues.find({"_id": {"$in": [m["league_id"] for m in memberships]},
                                       "season_id": season_id, "status": "active"}, sort=[("_id", ASCENDING)]).to_list()

    @staticmethod
    def _replay(doc: dict[str, Any], name: str, description: str | None) -> tuple[dict[str, Any], bool]:
        if (doc["name"], doc["description"]) != (name, description):
            raise LeagueError("idempotency_conflict")
        return doc, False

    async def create(self, user_id: Any, season_id: int, name: str, description: str | None,
                     request_id: str, now: datetime) -> tuple[dict[str, Any], bool]:
        await self.ensure_indexes()
        key = {"owner_id": user_id, "season_id": season_id, "create_request_id": request_id}

        async def change(session: Any) -> tuple[dict[str, Any], bool]:
            await self._current_season(season_id, session)
            existing = await self.leagues.find_one(key, session=session)
            if existing is not None:
                return self._replay(existing, name, description)
            await self._saved_team(user_id, season_id, session)
            league = {"_id": ObjectId(), **key, "name": name, "description": description,
                      "invite_code": new_code(), "status": "active", "member_count": 1, "revision": 1,
                      "created_at": now, "updated_at": now}
            await self.leagues.insert_one(league, session=session)
            await self.members.insert_one(self._membership(league, user_id, now), session=session)
            return league, True

        for _ in range(5):
            try:
                return await self.transaction(change)
            except DuplicateKeyError:
                existing = await self.leagues.find_one(key)
                if existing is not None:
                    return self._replay(existing, name, description)
                # An invitation collision aborts the whole transaction; retry with a fresh random code.
        raise LeagueError("league_unavailable")

    @staticmethod
    def _membership(league: dict[str, Any], user_id: Any, now: datetime) -> dict[str, Any]:
        return {"_id": ObjectId(), "league_id": league["_id"], "season_id": league["season_id"],
                "user_id": user_id, "state": "active", "joined_at": now, "last_joined_at": now, "updated_at": now}

    async def _touch(self, league: dict[str, Any], delta: int, now: datetime, session: Any, *,
                     close: bool = False) -> None:
        fields = {"member_count": league["member_count"] + delta, "revision": league["revision"] + 1, "updated_at": now}
        if close:
            fields.update(status="closed", closed_at=now)
        changed = await self.leagues.update_one({"_id": league["_id"], "revision": league["revision"],
                                                 "status": "active"}, {"$set": fields}, session=session)
        if changed.matched_count != 1:
            raise LeagueError("membership_conflict")

    async def join(self, user_id: Any, season_id: int, code: str, now: datetime) -> dict[str, Any]:
        await self.ensure_indexes()

        async def change(session: Any) -> dict[str, Any]:
            await self._current_season(season_id, session)
            league = await self.leagues.find_one({"invite_code": code, "status": "active"}, session=session)
            if league is None:
                raise LeagueError("league_not_found")
            if league["season_id"] != season_id:
                raise LeagueError("league_season_closed")
            await self._saved_team(user_id, season_id, session)
            key = {"league_id": league["_id"], "user_id": user_id}
            member = await self.members.find_one(key, session=session)
            if member is not None:
                if member["season_id"] != season_id or member["state"] not in ("active", "left", "removed"):
                    raise LeagueError("league_unavailable")
                if member["state"] == "removed":
                    raise LeagueError("member_removed")
                if member["state"] == "active":
                    return league
                await self.members.update_one({**key, "state": "left"},
                                              {"$set": {"state": "active", "last_joined_at": now, "updated_at": now}},
                                              session=session)
            else:
                await self.members.insert_one(self._membership(league, user_id, now), session=session)
            await self._touch(league, 1, now, session)
            return {**league, "member_count": league["member_count"] + 1}

        for _ in range(5):
            try:
                return await self.transaction(change)
            except DuplicateKeyError:
                # Concurrent first joins can lose the unique membership insert without a transient label.
                continue
        raise LeagueError("membership_conflict")

    async def leave(self, league_id: ObjectId, user_id: Any, now: datetime) -> None:
        await self.ensure_indexes()

        async def change(session: Any) -> None:
            league = await self.leagues.find_one({"_id": league_id}, session=session)
            member = await self.members.find_one({"league_id": league_id, "user_id": user_id}, session=session)
            if league is None or member is None or member["state"] == "removed":
                raise LeagueError("league_not_found")
            if member["state"] == "left":
                return
            if league["status"] != "active":
                raise LeagueError("league_not_found")
            if league["owner_id"] == user_id and league["member_count"] != 1:
                raise LeagueError("admin_cannot_leave")
            await self.members.update_one({"_id": member["_id"], "state": "active"},
                                          {"$set": {"state": "left", "updated_at": now}}, session=session)
            await self._touch(league, -1, now, session, close=league["owner_id"] == user_id)

        await self.transaction(change)

    async def remove(self, league_id: ObjectId, user_id: Any, member_id: ObjectId, now: datetime) -> None:
        await self.ensure_indexes()

        async def change(session: Any) -> None:
            league = await self.authorized(league_id, user_id, session=session)
            if league["owner_id"] != user_id:
                raise LeagueError("admin_required")
            target = await self.members.find_one({"_id": member_id, "league_id": league_id,
                                                  "season_id": league["season_id"]}, session=session)
            if target is None:
                raise LeagueError("league_not_found")
            if target["user_id"] == league["owner_id"]:
                raise LeagueError("cannot_remove_admin")
            if target["state"] == "removed":
                return
            await self.members.update_one({"_id": member_id},
                                          {"$set": {"state": "removed", "removed_by": user_id, "updated_at": now}},
                                          session=session)
            await self._touch(league, -int(target["state"] == "active"), now, session)

        await self.transaction(change)
