"""The signed-in user's saved squad, and the public squad-editing window.

GET  /api/transfer-window  public: whether squads can be changed now (server time, approved lock rules)
GET  /api/me/team          the user's saved squad for the current season (or `team: null`) and its transfer status
PUT  /api/me/team          create or update it: same-origin, server-validated, version-checked, lock-enforced,
                           transfer-limited against the user's last locked squad
GET  /api/me/locks         read-only: the user's own locked matchday squads this season

The owner is always the session's user; no endpoint takes a user id. Errors carry
{"detail": {"code", "message"}} with a Hebrew message for the user.
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError

from app.api.auth import NO_STORE, CurrentUser, Now, SameOrigin
from app.core.database import DatabaseNotConfiguredError
from app.models.fantasy import Season
from app.repositories.fantasy import FantasyRepository
from app.repositories.squad_locks import LockStore
from app.repositories.teams import TeamRecord, TeamStore, TeamVersionConflict, TeamWriteRefused
from app.services.deadlines import DeadlineUnverifiable
from app.services.fantasy_queries import DataNotSyncedError
from app.services.matchday_locks import gate_window, moved_after_lock, overdue_rounds
from app.services.squad_rules import SquadIn, SquadRules, validate_squad
from app.services.squad_window import FeedDeadline, SquadWindow, matchday_schedule, squad_window
from app.services.transfers import TransferPolicy, limit_message, transfer_status

router = APIRouter(tags=["teams"])

MAX_TEAM_NAME = 40


class TeamSaveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    squad: SquadIn
    expected_version: StrictInt | None = Field(default=None, ge=1)  # null: "I have no saved team yet"
    name: str | None = Field(default=None, max_length=MAX_TEAM_NAME)


# --- dependencies -------------------------------------------------------------------------------------
def get_repo(request: Request) -> FantasyRepository:
    db = getattr(request.app.state, "db", None)
    if db is None:
        raise DatabaseNotConfiguredError("MONGODB_URI is not set")
    return FantasyRepository(db)


async def get_team_store(request: Request) -> TeamStore:
    db = getattr(request.app.state, "db", None)
    if db is None:
        raise DatabaseNotConfiguredError("MONGODB_URI is not set")
    store = TeamStore(db)
    if not getattr(request.app.state, "team_indexes_ready", False):
        await store.ensure_indexes()  # idempotent; the unique (user_id, season_id) index prevents duplicate teams
        request.app.state.team_indexes_ready = True
    return store


async def get_lock_store(request: Request) -> LockStore:
    db = getattr(request.app.state, "db", None)
    if db is None:
        raise DatabaseNotConfiguredError("MONGODB_URI is not set")
    store = LockStore(db)
    if not getattr(request.app.state, "lock_indexes_ready", False):
        await store.ensure_indexes()  # idempotent; unique (user_id, season_id, round_id) snapshots
        request.app.state.lock_indexes_ready = True
    return store


Repo = Annotated[FantasyRepository, Depends(get_repo)]
Teams = Annotated[TeamStore, Depends(get_team_store)]
Locks = Annotated[LockStore, Depends(get_lock_store)]


# --- helpers ------------------------------------------------------------------------------------------
async def current_season(repo: FantasyRepository) -> Season:
    season = await repo.latest_season()
    if season is None:
        raise DataNotSyncedError("No season has been synchronized yet.")
    return season


def feed_deadline(season: Season) -> FeedDeadline:
    """Sport5's stated deadline for its current round, checked against the fixtures' lock time."""
    return FeedDeadline.of_season(season)


def upcoming_round(window: SquadWindow) -> int | None:
    return window.next_matchday.round_id if window.next_matchday else None


async def window_for(repo: FantasyRepository, teams: TeamStore, locks: LockStore, season: Season, now) -> SquadWindow:
    """The schedule's window, kept closed while a tracked matchday lock has not finished capturing squads."""
    fixtures = await repo.fixtures(season.id)
    feed = feed_deadline(season)
    window = squad_window(season.rounds, fixtures, now, feed)
    if not window.editable:
        return window
    try:
        matchdays, _ = matchday_schedule(season.rounds, fixtures, now, feed)
    except DeadlineUnverifiable:  # squad_window already failed closed on this; kept for safety
        return window
    records = await locks.round_locks(season.id)
    pending = overdue_rounds(matchdays, await teams.earliest_created_at(season.id), records, now)
    return gate_window(window, pending, moved_after_lock(matchdays, records, now))


def _formation(squad: dict[str, Any]) -> str | None:
    try:
        return SquadIn.model_validate(squad).formation()
    except ValidationError:
        return None


def team_body(team: TeamRecord | None, unavailable: list[int] | None = None) -> dict[str, Any] | None:
    if team is None:
        return None
    return {"name": team.name, "squad": team.squad, "version": team.version, "formation": _formation(team.squad),
            "created_at": team.created_at.isoformat(), "updated_at": team.updated_at.isoformat(),
            "unavailable_player_ids": unavailable or []}


def _ids(squad: dict[str, Any]) -> list[int]:
    starters = [pid for line in squad.get("starters", {}).values() for pid in line]
    return starters + [pid for pid in squad.get("bench", {}).values() if pid is not None]


def error(status: int, code: str, message: str, **extra: Any) -> JSONResponse:
    return JSONResponse({"detail": {"code": code, "message": message, **extra}}, status_code=status, headers=NO_STORE)


# --- routes -------------------------------------------------------------------------------------------
@router.get("/transfer-window")
async def transfer_window(repo: Repo, teams: Teams, locks: Locks, now: Now) -> JSONResponse:
    season = await current_season(repo)
    window = await window_for(repo, teams, locks, season, now)
    return JSONResponse({"season_id": season.id, "server_time": now.isoformat(), "window": window.as_dict()},
                        headers=NO_STORE)


@router.get("/me/team")
async def my_team(user: CurrentUser, repo: Repo, teams: Teams, locks: Locks, now: Now) -> JSONResponse:
    season = await current_season(repo)
    team = await teams.get(user.key, season.id)
    unavailable: list[int] = []
    if team is not None:
        # A saved squad is returned as saved: changed prices or metadata never invalidate it on load.
        ids = _ids(team.squad)
        pool = await repo.pool_players_by_id(season.id, ids)
        unavailable = sorted(set(ids) - set(pool))
    window = await window_for(repo, teams, locks, season, now)
    baseline = await locks.latest_snapshot(user.key, season.id)
    transfers = transfer_status(team.squad if team else None, baseline, TransferPolicy.for_season(season), upcoming_round(window))
    return JSONResponse({"season_id": season.id, "team": team_body(team, unavailable), "window": window.as_dict(),
                         "transfers": transfers.as_dict()}, headers=NO_STORE)


@router.get("/me/locks")
async def my_locks(user: CurrentUser, repo: Repo, locks: Locks) -> JSONResponse:
    season = await current_season(repo)
    snapshots = await locks.user_snapshots(user.key, season.id)
    return JSONResponse({"season_id": season.id, "locks": [s.as_dict() for s in snapshots]}, headers=NO_STORE)


@router.put("/me/team")
async def save_my_team(body: TeamSaveIn, user: CurrentUser, _: SameOrigin, repo: Repo, teams: Teams, locks: Locks,
                       now: Now) -> JSONResponse:
    season = await current_season(repo)
    window = await window_for(repo, teams, locks, season, now)
    if not window.editable:
        return error(423, "squad_locked" if window.state != "unavailable" else "window_unavailable",
                     window.message, window=window.as_dict())

    ids = body.squad.player_ids()
    pool = await repo.pool_players_by_id(season.id, ids)
    issues = validate_squad(body.squad, pool, SquadRules.from_season(season.rules))
    if issues:
        return error(422, "invalid_squad", issues[0].message, issues=[i.as_dict() for i in issues])

    # Transfers are counted by the server from player ids against the user's last locked squad; nothing the
    # client sends about transfers is used.
    baseline = await locks.latest_snapshot(user.key, season.id)
    policy = TransferPolicy.for_season(season)
    transfers = transfer_status(body.squad.canonical(), baseline, policy, upcoming_round(window))
    if transfers.rules_unavailable:
        return error(423, "transfer_rules_unavailable",
                     "לא ניתן לאמת כרגע את מספר ההעברות המותר במחזור, ולכן שמירת הקבוצה חסומה זמנית. נסו שוב מאוחר יותר.",
                     window=window.as_dict())
    if transfers.exceeded:
        return error(422, "transfer_limit_exceeded", limit_message(transfers), transfers=transfers.as_dict())

    name = (body.name or "").strip() or None
    # The write itself is conditional on the database clock being before this window's lock and on the team
    # not being fenced for it, so a save that reaches MongoDB after the deadline is never committed.
    deadline = window.closes_at
    window_round = window.next_matchday.round_id if window.next_matchday else None
    try:
        if body.expected_version is None:
            team = await teams.create(user.key, season.id, body.squad.canonical(), name, now, deadline=deadline)
        else:
            team = await teams.update(user.key, season.id, body.expected_version, body.squad.canonical(), name, now,
                                      deadline=deadline, window_round_id=window_round)
    except TeamWriteRefused:
        return error(423, "deadline_passed", "מועד הנעילה של המחזור עבר לפני שהשמירה הושלמה, ולכן הקבוצה לא נשמרה.",
                     window=window.as_dict())
    except TeamVersionConflict:
        current = await teams.get(user.key, season.id)
        return error(409, "version_conflict",
                     "הקבוצה עודכנה בינתיים בחלון או במכשיר אחר. טענו את הגרסה השמורה העדכנית לפני שמירה נוספת.",
                     current=team_body(current))
    return JSONResponse({"season_id": season.id, "team": team_body(team), "window": window.as_dict(),
                         "transfers": transfer_status(team.squad, baseline, policy, upcoming_round(window)).as_dict()},
                        headers=NO_STORE)
