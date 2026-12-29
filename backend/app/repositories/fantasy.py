"""MongoDB access for synchronized fantasy data.

Every record is scoped by `season_id` and keyed by its original Sport5 id, so the same Sport5 id in
two seasons never collides and re-syncing a season updates records in place.
Points stored here are Sport5's official values; `player_round_stats.source` leaves room for
reconstructed points (app.scoring) under the same key without overwriting them.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, TypeVar

from pydantic import BaseModel
from pymongo import ASCENDING, DESCENDING, IndexModel, UpdateOne
from pymongo.errors import BulkWriteError, DuplicateKeyError

from app.models.fantasy import (
    Fixture,
    Player,
    PlayerMatchdayStatistics,
    PlayerRoundPoints,
    PlayerSeasonStats,
    PositionName,
    Round,
    Season,
    SquadPlayer,
    StatComponent,
    Team,
)
from app.services.player_eligibility import Eligibility, load_eligibility
from app.services.sport5_selection import SELECTION, SELECTION_HISTORY, Sport5Selection, load_selection

M = TypeVar("M", bound=BaseModel)

OFFICIAL = "official"
RECONSTRUCTED = "reconstructed"

INDEXES: dict[str, list[IndexModel]] = {
    "seasons": [
        IndexModel([("id", ASCENDING)], unique=True, name="season_id_unique"),
        IndexModel([("synced_at", DESCENDING)], name="synced_at"),
    ],
    "teams": [IndexModel([("season_id", ASCENDING), ("id", ASCENDING)], unique=True, name="season_team_unique")],
    "rounds": [IndexModel([("season_id", ASCENDING), ("id", ASCENDING)], unique=True, name="season_round_unique")],
    "fixtures": [
        IndexModel([("season_id", ASCENDING), ("id", ASCENDING)], unique=True, name="season_fixture_unique"),
        IndexModel([("season_id", ASCENDING), ("round_id", ASCENDING)], name="season_round"),
    ],
    "players": [
        IndexModel([("season_id", ASCENDING), ("id", ASCENDING)], unique=True, name="season_player_unique"),
        IndexModel([("season_id", ASCENDING), ("team_id", ASCENDING)], name="season_team"),
        IndexModel([("season_id", ASCENDING), ("position", ASCENDING)], name="season_position"),
    ],
    "player_round_stats": [
        IndexModel(
            [("season_id", ASCENDING), ("player_id", ASCENDING), ("round_id", ASCENDING), ("source", ASCENDING)],
            unique=True,
            name="season_player_round_source_unique",
        ),
        IndexModel([("season_id", ASCENDING), ("round_id", ASCENDING)], name="season_round"),
    ],
    "player_match_stats": [
        IndexModel(
            [("season_id", ASCENDING), ("player_id", ASCENDING), ("fixture_id", ASCENDING), ("source", ASCENDING)],
            unique=True,
            name="season_player_fixture_source_unique",
        ),
        IndexModel([("season_id", ASCENDING), ("round_id", ASCENDING)], name="season_round"),
    ],
    "fixture_results": [
        IndexModel([("season_id", ASCENDING), ("fixture_id", ASCENDING)], unique=True, name="season_fixture_unique"),
    ],
    "player_season_stats": [
        IndexModel([("season_id", ASCENDING), ("player_id", ASCENDING)], unique=True, name="season_player_unique"),
    ],
    "uefa_club_coefficients": [
        IndexModel([("ranking_year", ASCENDING), ("sport5_team_id", ASCENDING)], unique=True, name="ranking_year_team_unique"),
        IndexModel([("ranking_year", ASCENDING), ("uefa_club_id", ASCENDING)], name="ranking_year_uefa_club"),
    ],
    "uefa_ranking_snapshots": [
        IndexModel([("ranking_year", ASCENDING), ("snapshot_sha256", ASCENDING)], unique=True, name="ranking_year_sha_unique"),
    ],
    "uefa_club_rankings": [
        IndexModel([("ranking_year", ASCENDING), ("snapshot_sha256", ASCENDING), ("uefa_club_id", ASCENDING)],
                   unique=True, name="ranking_year_sha_club_unique"),
    ],
    "uefa_club_strength_preseason": [
        IndexModel([("sport5_season_id", ASCENDING), ("sport5_team_id", ASCENDING), ("feature_version", ASCENDING)],
                   unique=True, name="season_team_version_unique"),
    ],
    "prediction_features": [
        IndexModel([("dataset_version", ASCENDING), ("season_id", ASCENDING), ("round_id", ASCENDING), ("player_id", ASCENDING)],
                   unique=True, name="version_season_round_player_unique"),
    ],
    "prediction_targets": [
        IndexModel([("dataset_version", ASCENDING), ("season_id", ASCENDING), ("round_id", ASCENDING), ("player_id", ASCENDING)],
                   unique=True, name="version_season_round_player_unique"),
    ],
    # Append-only pool captures: one document per capture, never updated or deleted.
    "pool_captures": [
        IndexModel([("capture_id", ASCENDING)], unique=True, name="capture_id_unique"),
        IndexModel([("season_id", ASCENDING), ("round_id", ASCENDING), ("captured_at", ASCENDING)], name="season_round_captured"),
    ],
    "backtest_runs": [IndexModel([("run_id", ASCENDING)], unique=True, name="run_id_unique")],
    "player_snapshots": [
        IndexModel(
            [("season_id", ASCENDING), ("round_id", ASCENDING), ("player_id", ASCENDING)],
            unique=True,
            name="season_round_player_unique",
        ),
    ],
    # Players deleted by the earlier (deprecated) registration cleanup; the sync never writes them back.
    "player_exclusions": [
        IndexModel([("season_id", ASCENDING), ("player_id", ASCENDING)], unique=True, name="season_player_unique"),
    ],
    # UEFA List A/B registration evidence (app.services.player_eligibility), written only by the eligibility
    # refresh. Informational: it never decides selectability.
    "player_eligibility": [
        IndexModel([("season_id", ASCENDING), ("player_id", ASCENDING)], unique=True, name="season_player_unique"),
    ],
    "maintenance_log": [IndexModel([("at", DESCENDING)], name="at")],
    # Sport5 team-builder selectability (app.services.sport5_selection): one current snapshot per season,
    # replaced snapshots kept in the history.
    SELECTION: [IndexModel([("season_id", ASCENDING)], unique=True, name="season_unique")],
    SELECTION_HISTORY: [IndexModel([("season_id", ASCENDING), ("replaced_at", DESCENDING)], name="season_replaced")],
}


@dataclass
class WriteCounts:
    inserted: int = 0
    updated: int = 0


def to_document(model: BaseModel, **extra: Any) -> dict[str, Any]:
    """Datetimes stay native BSON dates. Sport5's are naive and round-trip unchanged (tz_aware=False).

    Fields a model lists in `NOT_STORED` (attached by the API at read time) are left out.
    """
    return {**model.model_dump(exclude=set(getattr(type(model), "NOT_STORED", ()))), **extra}


def season_document(season: Season) -> dict[str, Any]:
    """Rounds live in their own collection; rules use JSON mode because BSON keys must be strings."""
    return {**season.model_dump(exclude={"rounds", "rules"}), "rules": season.rules.model_dump(mode="json")}


def from_document(model: type[M], doc: dict[str, Any]) -> M:
    return model.model_validate(doc)  # _id, season_id, synced_at etc. are ignored as extra fields


# MongoDB returns only 101 documents in a query's first batch, so a longer list costs a second round trip to the
# database. One batch holds every list read here (it is still capped at 16 MB by the server).
READ_BATCH = 5000


class FantasyRepository:
    def __init__(self, db: Any):
        self._db = db

    async def ensure_indexes(self) -> None:
        for name, indexes in INDEXES.items():
            await self._db[name].create_indexes(indexes)

    # Writes -----------------------------------------------------------------------------------

    async def upsert(
        self,
        collection: str,
        docs: list[dict[str, Any]],
        key: tuple[str, ...],
        synced_at: datetime,
        on_insert: dict[str, Any] | None = None,
    ) -> WriteCounts:
        """Insert or update each doc by its natural key; never deletes."""
        if not docs:
            return WriteCounts()
        ops = []
        for doc in docs:
            update: dict[str, Any] = {"$set": {**doc, "synced_at": synced_at}}
            if on_insert:
                update["$setOnInsert"] = on_insert
            ops.append(UpdateOne({k: doc[k] for k in key}, update, upsert=True))
        result = await self._db[collection].bulk_write(ops, ordered=False)
        return WriteCounts(inserted=result.upserted_count, updated=result.matched_count)

    async def insert_missing(self, collection: str, docs: list[dict[str, Any]], key: tuple[str, ...]) -> WriteCounts:
        """Insert documents whose key does not exist yet; existing documents are never modified.

        Uses `$setOnInsert` only, so a retry or a concurrent writer cannot change stored values. A unique-key
        race between concurrent writers surfaces as duplicate-key errors, which mean "already stored".
        """
        if not docs:
            return WriteCounts()
        ops = [UpdateOne({k: d[k] for k in key}, {"$setOnInsert": d}, upsert=True) for d in docs]
        try:
            result = await self._db[collection].bulk_write(ops, ordered=False)
        except BulkWriteError as exc:
            errors = exc.details.get("writeErrors", [])
            if any(e.get("code") != 11000 for e in errors):
                raise
            return WriteCounts(inserted=exc.details.get("nUpserted", 0), updated=0)
        return WriteCounts(inserted=result.upserted_count, updated=0)

    async def insert_capture(self, doc: dict[str, Any]) -> bool:
        """Append one pool capture. Returns False if an identical capture id is already stored."""
        try:
            await self._db.pool_captures.insert_one(doc)
        except DuplicateKeyError:
            return False
        return True

    async def excluded_player_ids(self, season_id: int) -> set[int]:
        """Players deleted by the earlier registration cleanup; a sync must not write them back. Exclusions lifted
        by the selection migration (`lifted_at`) are kept as records but no longer exclude."""
        docs = await self._db.player_exclusions.find({"season_id": season_id, "lifted_at": {"$exists": False}}).to_list(None)
        return {d["player_id"] for d in docs}

    async def eligibility(self, season_id: int) -> Eligibility:
        """The season's UEFA registration evidence (informational; never decides selectability)."""
        return await load_eligibility(self._db, season_id)

    async def selection(self, season: Season) -> Sport5Selection:
        """Who can be picked: the season's approved Sport5 selection snapshot (valid until an explicit refresh;
        nobody is selectable while it is missing or invalid)."""
        return await self.selection_of(season.id, season.current_round_id)

    async def selection_of(self, season_id: int, current_round_id: int | None) -> Sport5Selection:
        return await load_selection(self._db, season_id, current_round_id)

    async def mark_players_left_pool(self, season_id: int, synced_at: datetime) -> int:
        """Flag players missing from the latest pool instead of deleting them."""
        result = await self._db.players.update_many(
            {"season_id": season_id, "in_pool": True, "synced_at": {"$ne": synced_at}},
            {"$set": {"in_pool": False}},
        )
        return result.modified_count

    async def delete_stale(self, collection: str, scope: dict[str, Any], synced_at: datetime) -> int:
        """Delete documents in `scope` that the sync at `synced_at` did not rewrite.

        Callers pass a scope that names only derived (reconstructed) data and call this only after that
        sync's upserts for the same scope succeeded, so a failed sync never removes anything.
        """
        result = await self._db[collection].delete_many({**scope, "synced_at": {"$ne": synced_at}})
        return result.deleted_count

    async def reconstructed_fixture_ids(self, season_id: int) -> list[int]:
        return await self._db.player_match_stats.distinct("fixture_id", {"season_id": season_id, "source": RECONSTRUCTED})

    # Reads ------------------------------------------------------------------------------------

    async def latest_season(self) -> Season | None:
        """The current season (as Sport5 flags it) with its rounds; previous seasons synced for history
        are never served as current. Falls back to the most recently synced season."""
        doc = await self._latest_season_document()
        if doc is None:
            return None
        rounds = await self._find(Round, "rounds", {"season_id": doc["id"]}, sort=[("index", ASCENDING), ("id", ASCENDING)])
        return Season.model_validate({**doc, "rounds": [r.model_dump() for r in rounds]})

    async def latest_season_ids(self) -> tuple[int, int | None] | None:
        """(season id, current round id) of `latest_season`, without reading its rounds."""
        doc = await self._latest_season_document()
        return None if doc is None else (doc["id"], doc.get("current_round_id"))

    async def _latest_season_document(self) -> dict[str, Any] | None:
        doc = await self._db.seasons.find_one({"is_current": True}, sort=[("synced_at", DESCENDING)])
        return doc if doc is not None else await self._db.seasons.find_one({}, sort=[("synced_at", DESCENDING)])

    async def teams(self, season_id: int) -> list[Team]:
        return await self._find(Team, "teams", {"season_id": season_id}, sort=[("id", ASCENDING)])

    async def fixtures(self, season_id: int) -> list[Fixture]:
        return await self._find(Fixture, "fixtures", {"season_id": season_id}, sort=[("kickoff", ASCENDING), ("id", ASCENDING)])

    async def players(
        self, season_id: int, team_id: int | None = None, position: PositionName | None = None
    ) -> list[Player]:
        query: dict[str, Any] = {"season_id": season_id, "in_pool": True}
        if team_id is not None:
            query["team_id"] = team_id
        if position is not None:
            query["position"] = position
        return await self._find(Player, "players", query, sort=[("id", ASCENDING)])

    async def squad_players(self, season_id: int) -> list[SquadPlayer]:
        """Every pool player, reading only the fields the squad page shows."""
        fields = {name: 1 for name in SquadPlayer.model_fields if name not in SquadPlayer.ATTACHED}
        docs = await self._db.players.find({"season_id": season_id, "in_pool": True}, {**fields, "_id": 0},
                                           sort=[("id", ASCENDING)], batch_size=READ_BATCH).to_list()
        return [from_document(SquadPlayer, d) for d in docs]

    async def player(self, season_id: int, player_id: int) -> Player | None:
        doc = await self._db.players.find_one({"season_id": season_id, "id": player_id})
        return None if doc is None else from_document(Player, doc)

    async def player_rounds(self, season_id: int, player_id: int) -> list[PlayerRoundPoints]:
        """One row per round, combining the official and reconstructed records kept separately."""
        docs = await self._db.player_round_stats.find(
            {"season_id": season_id, "player_id": player_id}, sort=[("round_id", ASCENDING)]
        ).to_list()
        rounds: dict[int, PlayerRoundPoints] = {}
        for d in docs:
            row = rounds.setdefault(d["round_id"], PlayerRoundPoints(round_id=d["round_id"], official_points=None))
            if d["source"] == OFFICIAL:
                row.official_points = d["points"]
                row.official_stats = {k: StatComponent.model_validate(v) for k, v in d["stats"].items()} \
                    if d.get("stats") is not None else None
            elif d["source"] == RECONSTRUCTED:
                row.reconstructed_points = d["points"]
                row.matches_played = d["matches_played"]
                row.minutes = d["minutes"]
                row.reconstruction_status = d["status"]
        return list(rounds.values())

    async def player_matches(self, season_id: int, player_id: int) -> list[PlayerMatchdayStatistics]:
        """One row per match, combining reconstructed rows with official per-match rows where fetched."""
        docs = await self._db.player_match_stats.find(
            {"season_id": season_id, "player_id": player_id}, sort=[("round_id", ASCENDING), ("fixture_id", ASCENDING)]
        ).to_list()
        rows: dict[int, PlayerMatchdayStatistics] = {}
        for d in docs:
            row = rows.setdefault(d["fixture_id"], PlayerMatchdayStatistics(
                fixture_id=d["fixture_id"], round_id=d["round_id"], team_id=d["team_id"], opponent_team_id=None,
                has_played=None, official_points=None, official_stats=None,
            ))
            if d["source"] == OFFICIAL:
                row.has_played = d["has_played"]
                row.official_points = d["points"]
                row.official_stats = d["stats"] or None
            elif d["source"] == RECONSTRUCTED:
                row.started = d["started"]
                row.minutes = d["minutes"]
                row.reconstructed_points = d["points"]
                row.reconstructed_components = d["components"]
                row.reconstruction_status = d["status"]
                row.reconstruction_issues = d["issues"] + d.get("match_issues", [])
                row.appearance_status = d.get("appearance_status")
        return sorted(rows.values(), key=lambda r: (r.round_id or 0, r.fixture_id))

    async def fixture(self, season_id: int, fixture_id: int) -> Fixture | None:
        doc = await self._db.fixtures.find_one({"season_id": season_id, "id": fixture_id})
        return None if doc is None else from_document(Fixture, doc)

    async def fixture_player_rows(self, season_id: int, fixture_id: int) -> list[dict[str, Any]]:
        """Raw reconstructed per-player rows of one match (one per participant)."""
        return await self._db.player_match_stats.find(
            {"season_id": season_id, "fixture_id": fixture_id, "source": RECONSTRUCTED}, sort=[("player_id", ASCENDING)]
        ).to_list()

    async def players_by_id(self, season_id: int, player_ids: list[int]) -> dict[int, Player]:
        """Stored players of the season, including those that have since left the pool."""
        docs = await self._db.players.find({"season_id": season_id, "id": {"$in": player_ids}}).to_list()
        return {d["id"]: from_document(Player, d) for d in docs}

    async def pool_players_by_id(self, season_id: int, player_ids: list[int]) -> dict[int, Player]:
        """Players of the season's current pool only (what a squad may be saved with)."""
        docs = await self._db.players.find({"season_id": season_id, "in_pool": True, "id": {"$in": list(player_ids)}}).to_list()
        return {d["id"]: from_document(Player, d) for d in docs}

    async def seasons_with_teams(self) -> list[tuple[int, datetime | None, dict[int, str | None]]]:
        """Every stored season: (season id, earliest round start, {team id: name})."""
        out = []
        for season_id in sorted(await self._db.seasons.distinct("id", {})):
            rounds = await self._db.rounds.find({"season_id": season_id}).to_list()
            starts = [r["start"] for r in rounds if r.get("start") is not None]
            teams = await self._db.teams.find({"season_id": season_id}).to_list()
            out.append((season_id, min(starts) if starts else None, {t["id"]: t.get("name") for t in teams}))
        return out

    async def documents(self, collection: str, query: dict[str, Any]) -> list[dict[str, Any]]:
        """Raw documents (without _id) for read-only bulk consumers such as the prediction dataset."""
        docs = await self._db[collection].find(query).to_list()
        return [{k: v for k, v in d.items() if k != "_id"} for d in docs]

    async def document(self, collection: str, query: dict[str, Any]) -> dict[str, Any] | None:
        d = await self._db[collection].find_one(query)
        return None if d is None else {k: v for k, v in d.items() if k != "_id"}

    async def season_stats(self, season_id: int, player_id: int | None = None) -> dict[int, PlayerSeasonStats]:
        query: dict[str, Any] = {"season_id": season_id}
        if player_id is not None:
            query["player_id"] = player_id
        docs = await self._db.player_season_stats.find(query).to_list()
        return {d["player_id"]: from_document(PlayerSeasonStats, d) for d in docs}

    async def _find(self, model: type[M], collection: str, query: dict[str, Any], sort: list[tuple[str, int]]) -> list[M]:
        docs = await self._db[collection].find(query, sort=sort, batch_size=READ_BATCH).to_list()
        return [from_document(model, d) for d in docs]
