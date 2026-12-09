"""Read-only API: official Sport5 matchday points/statistics per player, and the user's own results (17E.2).

Player data is public (like /api/players); results are the signed-in user's own (no user id is accepted).
Every value comes from official_round_points, legacy official player rows, or matchday_results; nothing is written
here (not even indexes). Availability is explicit: a category Sport5 did not send is `available: false`
with count null, never 0. `points` is null unless Sport5 sent a value (`points_reported`); `participation` is played / did_not_play / no_data (with its Sport5 evidence);
`completeness` is complete / partial / no_data; `finality` is provisional / final; `status` is
not_captured when nothing has been synced for that player and round.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from app.api.auth import NO_STORE, CurrentUser, Now
from app.api.teams import Repo, current_season, feed_deadline
from app.core.database import DatabaseNotConfiguredError
from app.repositories.scoring import MatchdayResultsStore, OfficialPointsStore
from app.repositories.teams import TeamStore
from app.services.deadlines import DeadlineUnverifiable
from app.services.matchday_status import matchday_statuses
from app.services.official_player_history import player_history
from app.services.official_points import checked_quality
from app.services.squad_window import matchday_schedule
from app.services.stat_catalog import category_points_sum, display

router = APIRouter(tags=["points"])
CATEGORY_POINTS_SOURCE = "sport5_statsData"  # Sport5 sends its own points per category


def _db(request: Request) -> Any:
    db = getattr(request.app.state, "db", None)
    if db is None:
        raise DatabaseNotConfiguredError("MONGODB_URI is not set")
    return db


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


INFERRED_EVIDENCE = "not_in_any_match_squad"


def participation_basis(doc: dict[str, Any]) -> str | None:
    """`reported`: Sport5 said so for this player (stats, hasPlayed or his match-sheet line).
    `inferred_from_complete_match_sheets`: he is on none of the round's complete match sheets. None: no_data."""
    if doc.get("participation") not in ("played", "did_not_play"):
        return None
    return "inferred_from_complete_match_sheets" if doc.get("evidence") == INFERRED_EVIDENCE else "reported"


def _summary(doc: dict[str, Any]) -> dict[str, Any]:
    return {"round_id": doc["round_id"], "points": doc.get("points"), "points_reported": doc.get("points") is not None,
            "participation": doc.get("participation"), "participation_basis": participation_basis(doc),
            "completeness": doc.get("completeness"), "finality": doc.get("finality"), "round_complete": doc.get("round_complete"),
            "captured_at": _iso(doc.get("captured_at")), "revision": doc.get("revision")}


def player_round_body(season_id: int, player_id: int, round_id: int, doc: dict[str, Any] | None) -> dict[str, Any]:
    if doc is None:
        return {"season_id": season_id, "player_id": player_id, "round_id": round_id, "status": "not_captured",
                "points": None, "points_reported": False, "participation": None, "participation_basis": None,
                "participation_evidence": None, "completeness": None,
                "stats_row": None, "finality": None,
                "round_complete": None, "captured_at": None, "revision": None, "stats": [], "games": [],
                "category_points": None}
    native = doc.get("native_stats")
    category_sum = category_points_sum(native)
    return {
        "season_id": season_id, "player_id": player_id, "round_id": round_id, "status": "captured",
        # points is Sport5's own value or null; it is never filled in (a player on no match sheet has null, not 0).
        "points": doc.get("points"), "points_reported": doc.get("points") is not None,
        "participation": doc.get("participation"), "participation_basis": participation_basis(doc),
        "participation_evidence": doc.get("evidence"), "completeness": doc.get("completeness"),
        "stats_row": doc.get("stats_row"), "finality": doc.get("finality"),
        "round_complete": doc.get("round_complete"), "captured_at": _iso(doc.get("captured_at")),
        "revision": doc.get("revision"), "source": doc.get("source"), "position": doc.get("position"),
        "team_id": doc.get("team_id"), "conflicts": doc.get("conflicts") or [],
        "stats": display(native, doc.get("position")) if native is not None else [],
        "games": [{"fixture_id": g.get("fixture_id"), "team_id": g.get("team_id"), "has_played": g.get("has_played"),
                   "points": g.get("points"),
                   "stats": display(g["native_stats"], doc.get("position")) if g.get("native_stats") is not None else []}
                  for g in doc.get("games") or []],
        # Sport5's own per-category points, when it sent them; never derived here.
        "category_points": None if native is None else {
            "source": CATEGORY_POINTS_SOURCE, "sum": category_sum,
            "equals_total": category_sum is not None and category_sum == doc.get("points")},
    }


@router.get("/players/{player_id}/rounds")
async def player_rounds(player_id: int, request: Request, repo: Repo, season_id: int | None = None) -> JSONResponse:
    season = season_id if season_id is not None else (await current_season(repo)).id
    docs = await player_history(repo, _db(request), season, player_id)
    return JSONResponse({"season_id": season, "player_id": player_id, "rounds": [_summary(d) for d in docs]})


@router.get("/players/{player_id}/rounds/{round_id}")
async def player_round(player_id: int, round_id: int, request: Request, repo: Repo,
                       season_id: int | None = None) -> JSONResponse:
    season = season_id if season_id is not None else (await current_season(repo)).id
    docs = await player_history(repo, _db(request), season, player_id, round_id)
    doc = docs[0] if docs else None
    return JSONResponse(player_round_body(season, player_id, round_id, doc))


MAX_ROUND_POINT_PLAYERS = 30  # a squad is 15; room for a draft being edited


def _player_ids(raw: str) -> list[int] | None:
    try:
        ids = sorted({int(part) for part in raw.split(",") if part.strip()})
    except ValueError:
        return None
    return ids if 0 < len(ids) <= MAX_ROUND_POINT_PLAYERS and all(i > 0 for i in ids) else None


@router.get("/rounds/{round_id}/points")
async def round_points(round_id: int, request: Request, repo: Repo, player_ids: str = Query(...),
                       season_id: int | None = None) -> JSONResponse:
    """One matchday's official records for a few players in one read (the My Team pitch), from the same
    official_round_points records that team scoring uses. A player with no captured record is simply absent:
    nothing is filled in, and a reported 0 stays distinguishable from no report (`points_reported`)."""
    ids = _player_ids(player_ids)
    if ids is None:
        return JSONResponse({"detail": f"player_ids: 1-{MAX_ROUND_POINT_PLAYERS} positive integers, comma separated"},
                            status_code=422)
    season = season_id if season_id is not None else (await current_season(repo)).id
    docs = await OfficialPointsStore(_db(request)).for_round(season, round_id, ids)
    players = [{"player_id": pid, **_summary(checked_quality(docs[pid]))} for pid in ids if pid in docs]
    return JSONResponse({"season_id": season, "round_id": round_id, "players": players}, headers=NO_STORE)


def result_body(doc: dict[str, Any]) -> dict[str, Any]:
    entry = dict(doc.get("entry") or {})
    entry["committed_at"] = _iso(entry.get("committed_at"))
    return {"round_id": doc["round_id"], "round_index": doc.get("round_index"), "status": doc.get("status"),
            "total": doc.get("total"), "entry": entry, "players": doc.get("players") or [],
            "substitutions": doc.get("substitutions") or [], "captain_id": doc.get("captain_id"),
            "vice_captain_id": doc.get("vice_captain_id"), "effective_captain_id": doc.get("effective_captain_id"),
            "captain_bonus": doc.get("captain_bonus"), "vice_captain_activated": doc.get("vice_captain_activated"),
            "missing": doc.get("missing") or [], "rules_version": doc.get("rules_version"),
            "revision": doc.get("revision"), "computed_at": _iso(doc.get("computed_at"))}


@router.get("/me/results")
async def my_results(user: CurrentUser, request: Request, repo: Repo, now: Now) -> JSONResponse:
    """The user's stored results, plus `matchdays`: every scheduled matchday's state (services/matchday_status.py),
    so a completed matchday awaiting scoring is told apart from one the user never entered. `matchdays` is null
    when the schedule cannot be verified (fail closed: nothing is then claimed pending or missing).
    Read-only: no index creation and no observed-lock markers (unlike the team endpoints)."""
    season = await current_season(repo)
    db = _db(request)
    docs = await MatchdayResultsStore(db).for_user(user.key, season.id)
    try:
        matchdays, _ = matchday_schedule(season.rounds, await repo.fixtures(season.id), now, feed_deadline(season))
    except DeadlineUnverifiable:
        statuses = None
    else:
        team = await TeamStore(db).get(user.key, season.id)
        statuses = matchday_statuses(team, matchdays, (d["round_id"] for d in docs), now)
    return JSONResponse({"season_id": season.id, "server_time": now.isoformat(),
                         "results": [result_body(d) for d in docs], "matchdays": statuses}, headers=NO_STORE)
