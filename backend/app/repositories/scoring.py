"""Official Sport5 player points per round (`official_round_points`) and user matchday results
(`matchday_results`), each with a revision log of superseded versions (Step 17E.2).

These collections are separate from the prediction/training data (`player_round_stats`,
`player_match_stats`, ...) and never touch `fantasy_teams`. Each write is guarded by the stored revision,
so two concurrent writers cannot both apply a change: the loser reports a conflict and changes nothing.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pymongo import ASCENDING, IndexModel
from pymongo.errors import DuplicateKeyError

OFFICIAL_POINTS = "official_round_points"
OFFICIAL_POINT_REVISIONS = "official_round_point_revisions"
OFFICIAL_SYNC_RUNS = "official_round_sync_runs"
RESULTS = "matchday_results"
RESULT_REVISIONS = "matchday_result_revisions"

_POINTS_KEY = ("season_id", "round_id", "player_id")
_RESULT_KEY = ("user_id", "season_id", "round_id")


def _utc(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return value


def _clean(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    if doc is None:
        return None
    return {k: _utc(v) for k, v in doc.items() if k != "_id"}


class _Revisioned:
    """Upsert keyed documents; a changed content hash archives the previous version first."""

    key: tuple[str, ...]

    def __init__(self, db: Any, current: str, revisions: str):
        self._current = db[current]
        self._revisions = db[revisions]

    async def ensure_indexes(self) -> None:
        await self._current.create_indexes([IndexModel([(k, ASCENDING) for k in self.key], unique=True, name="key_unique")])
        await self._revisions.create_indexes([IndexModel([(k, ASCENDING) for k in (*self.key, "revision")], unique=True,
                                                         name="key_revision_unique")])

    async def get(self, **key: Any) -> dict[str, Any] | None:
        return _clean(await self._current.find_one(key))

    async def write(self, doc: dict[str, Any], stored: dict[str, Any] | None, *, new_revision: bool, now: datetime) -> bool:
        """Insert, replace (new revision) or refresh status in place. False when another writer got there first."""
        key = {k: doc[k] for k in self.key}
        if stored is None:
            try:
                await self._current.insert_one({**doc, "revision": 1, "first_written_at": now, "written_at": now})
            except DuplicateKeyError:
                return False
            return True
        revision = stored["revision"]
        if new_revision:
            archived = {**stored, "superseded_at": now}
            try:
                await self._revisions.insert_one(archived)
            except DuplicateKeyError:
                pass  # archived by an earlier attempt that then lost the guarded update below
            update = {**doc, "revision": revision + 1, "first_written_at": stored.get("first_written_at", now), "written_at": now}
        else:
            update = {**doc, "revision": revision, "first_written_at": stored.get("first_written_at", now), "written_at": now}
        result = await self._current.update_one({**key, "revision": revision}, {"$set": update})
        return result.matched_count == 1

    async def revisions(self, **key: Any) -> list[dict[str, Any]]:
        docs = await self._revisions.find(key, sort=[("revision", ASCENDING)]).to_list()
        return [_clean(d) for d in docs]  # type: ignore[misc]


class OfficialPointsStore(_Revisioned):
    key = _POINTS_KEY

    def __init__(self, db: Any):
        super().__init__(db, OFFICIAL_POINTS, OFFICIAL_POINT_REVISIONS)
        self._runs = db[OFFICIAL_SYNC_RUNS]

    async def for_round(self, season_id: int, round_id: int, player_ids: list[int] | None = None) -> dict[int, dict[str, Any]]:
        query: dict[str, Any] = {"season_id": season_id, "round_id": round_id}
        if player_ids is not None:
            query["player_id"] = {"$in": sorted(set(player_ids))}
        return {d["player_id"]: _clean(d) for d in await self._current.find(query).to_list()}  # type: ignore[misc]

    async def for_player(self, season_id: int, player_id: int) -> list[dict[str, Any]]:
        docs = await self._current.find({"season_id": season_id, "player_id": player_id}, sort=[("round_id", ASCENDING)]).to_list()
        return [_clean(d) for d in docs]  # type: ignore[misc]

    async def log_run(self, summary: dict[str, Any]) -> None:
        await self._runs.insert_one(summary)


class MatchdayResultsStore(_Revisioned):
    key = _RESULT_KEY

    def __init__(self, db: Any):
        super().__init__(db, RESULTS, RESULT_REVISIONS)

    async def for_user(self, user_id: str, season_id: int) -> list[dict[str, Any]]:
        docs = await self._current.find({"user_id": user_id, "season_id": season_id}, sort=[("round_id", ASCENDING)]).to_list()
        return [_clean(d) for d in docs]  # type: ignore[misc]
