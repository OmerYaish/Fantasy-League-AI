"""The signed-in user's saved squad, and the public squad-editing window.

GET  /api/transfer-window  public: whether squads can be changed now (server time, approved lock rules)
GET  /api/me/team          the user's saved squad for the current season (or `team: null`) and its transfer status
PUT  /api/me/team          create or update it: same-origin, server-validated, version-checked, lock-enforced,
                           transfer-limited against the user's last locked squad. The same atomic write
                           records the squad as the entry of the matchday the window belongs to.
GET  /api/me/locks         read-only: the squads that applied to the user's locked matchdays this season
PUT  /api/me/team/name     name an existing unnamed team once, without changing its squad or entries

The owner is always the session's user; no endpoint takes a user id. Errors carry
{"detail": {"code", "message"}} with a Hebrew message for the user.
"""
from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError
from pymongo.errors import PyMongoError

from app.api.auth import NO_STORE, CurrentUser, Now, SameOrigin
from app.core.database import DatabaseNotConfiguredError
from app.models.fantasy import Season
from app.repositories.fantasy import FantasyRepository
from app.repositories.observed_locks import ObservedLocks
from app.repositories.teams import (TeamNameLocked, TeamNotFound, TeamRecord, TeamStore, TeamVersionConflict,
                                    TeamWriteRefused)
from app.services.deadlines import DeadlineUnverifiable
from app.services.fantasy_queries import DataNotSyncedError
from app.services.round_entries import gate_window, locked_squads, moved_after_lock, transfer_baseline
from app.services.squad_rules import SquadIn, SquadRules, validate_squad
from app.services.squad_window import (FeedDeadline, MatchdayTimes, SquadWindow, matchday_schedule, squad_window,
                                       unavailable)
from app.services.transfers import TransferPolicy, limit_message, transfer_status
from app.services.team_names import InvalidTeamName, saved_team_name, validate_team_name

router = APIRouter(tags=["teams"])
log = logging.getLogger(__name__)

class TeamSaveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    squad: SquadIn
    expected_version: StrictInt | None = Field(default=None, ge=1)  # null: "I have no saved team yet"
    name: StrictStr | None = None


class TeamNameIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: StrictStr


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


async def get_observed_locks(request: Request) -> ObservedLocks:
    db = getattr(request.app.state, "db", None)
    if db is None:
        raise DatabaseNotConfiguredError("MONGODB_URI is not set")
    store = ObservedLocks(db)
    if not getattr(request.app.state, "observed_indexes_ready", False):
        try:
            await store.ensure_indexes()  # idempotent; unique (season_id, round_id)
            request.app.state.observed_indexes_ready = True
        except PyMongoError as exc:
            # Never fails a read: schedule_for(for_save=True) retries and refuses the save if it still fails.
            log.warning("observed_round_locks indexes unavailable: %s", type(exc).__name__)
            store.indexes_ready = False
    return store


Repo = Annotated[FantasyRepository, Depends(get_repo)]
Teams = Annotated[TeamStore, Depends(get_team_store)]
Observed = Annotated[ObservedLocks, Depends(get_observed_locks)]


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


def to_observe(matchdays: list[MatchdayTimes], seen: dict[int, Any], now) -> list[MatchdayTimes]:
    """Matchdays whose lock has passed but that are not confirmed complete, and are not yet recorded.

    A completed matchday needs no marker: moving one of its matches' kickoff into the future makes that
    match end before its kickoff, which matchday_schedule already rejects (fail closed)."""
    return [m for m in matchdays if m.locks_at <= now and m.completed_at is None and m.round_id not in seen]


async def schedule_for(repo: FantasyRepository, observed: ObservedLocks, season: Season, now,
                       *, for_save: bool = False) -> tuple[SquadWindow, list[MatchdayTimes]]:
    """The schedule's window and matchdays. A lock that has passed is recorded on first sight while its
    matchday is in progress; a matchday whose observed lock the schedule now places in the future closes
    saving (fail closed). Unverifiable data yields an unavailable window and no matchdays.

    Markers are best effort for reads: a failed marker write is logged and the read continues; a failed
    marker read makes the window unavailable (200, editing closed). For a save (for_save) any marker
    failure raises, so the save is refused rather than admitted without the moved-schedule check."""
    fixtures = await repo.fixtures(season.id)
    feed = feed_deadline(season)
    window = squad_window(season.rounds, fixtures, now, feed)
    try:
        matchdays, _ = matchday_schedule(season.rounds, fixtures, now, feed)
    except DeadlineUnverifiable:  # squad_window already failed closed on this
        return window, []
    try:
        if for_save and not observed.indexes_ready:
            await observed.ensure_indexes()
        seen = await observed.observed(season.id)
    except PyMongoError as exc:
        if for_save:
            raise
        log.warning("observed_round_locks read failed: %s", type(exc).__name__)
        return unavailable("observed matchday locks could not be read"), matchdays
    for m in to_observe(matchdays, seen, now):
        try:
            await observed.record(season.id, m.round_id, m.locks_at, now)
        except PyMongoError as exc:
            if for_save:
                raise
            log.warning("observed_round_locks write failed for round %s: %s", m.round_id, type(exc).__name__)
    return gate_window(window, moved_after_lock(matchdays, seen, now)), matchdays


def _formation(squad: dict[str, Any]) -> str | None:
    try:
        return SquadIn.model_validate(squad).formation()
    except ValidationError:
        return None


def team_body(team: TeamRecord | None, unavailable: list[int] | None = None,
              unselectable: list[int] | None = None) -> dict[str, Any] | None:
    if team is None:
        return None
    return {"name": saved_team_name(team.name), "squad": team.squad, "version": team.version, "formation": _formation(team.squad),
            "created_at": team.created_at.isoformat(), "updated_at": team.updated_at.isoformat(),
            "unavailable_player_ids": unavailable or [],
            # Saved players Sport5's team builder no longer offers: kept in the squad, but cannot be picked again.
            "unselectable_player_ids": unselectable or []}


def _ids(squad: dict[str, Any]) -> list[int]:
    starters = [pid for line in squad.get("starters", {}).values() for pid in line]
    return starters + [pid for pid in squad.get("bench", {}).values() if pid is not None]


def error(status: int, code: str, message: str, **extra: Any) -> JSONResponse:
    return JSONResponse({"detail": {"code": code, "message": message, **extra}}, status_code=status, headers=NO_STORE)


# --- routes -------------------------------------------------------------------------------------------
@router.get("/transfer-window")
async def transfer_window(repo: Repo, observed: Observed, now: Now) -> JSONResponse:
    season = await current_season(repo)
    window, _ = await schedule_for(repo, observed, season, now)
    return JSONResponse({"season_id": season.id, "server_time": now.isoformat(), "window": window.as_dict()},
                        headers=NO_STORE)


@router.get("/me/team")
async def my_team(user: CurrentUser, repo: Repo, teams: Teams, observed: Observed, now: Now) -> JSONResponse:
    season = await current_season(repo)
    team = await teams.get(user.key, season.id)
    unavailable: list[int] = []
    unselectable: list[int] = []
    selection = await repo.selection(season)
    if team is not None:
        # A saved squad is returned as saved: changed prices or metadata never invalidate it on load.
        ids = _ids(team.squad)
        pool = await repo.pool_players_by_id(season.id, ids)
        unavailable = sorted(set(ids) - set(pool))
        # Sport5 selectability never removes a saved player; it is only reported (not at all while the selection
        # itself is unavailable: that is reported once, in `selection`).
        if selection.available:
            unselectable = selection.unselectable_ids(set(ids) - set(unavailable))
    window, matchdays = await schedule_for(repo, observed, season, now)
    baseline = transfer_baseline(team, matchdays, now)
    transfers = transfer_status(team.squad if team else None, baseline, TransferPolicy.for_season(season), upcoming_round(window))
    return JSONResponse({"season_id": season.id, "team": team_body(team, unavailable, unselectable), "window": window.as_dict(),
                         "transfers": transfers.as_dict(), "selection": selection.meta()}, headers=NO_STORE)


@router.get("/me/locks")
async def my_locks(user: CurrentUser, repo: Repo, teams: Teams, observed: Observed, now: Now) -> JSONResponse:
    season = await current_season(repo)
    team = await teams.get(user.key, season.id)
    _, matchdays = await schedule_for(repo, observed, season, now)
    return JSONResponse({"season_id": season.id, "locks": [s.as_dict() for s in locked_squads(team, matchdays, now)]},
                        headers=NO_STORE)


@router.put("/me/team")
async def save_my_team(body: TeamSaveIn, user: CurrentUser, _: SameOrigin, repo: Repo, teams: Teams,
                       observed: Observed, now: Now) -> JSONResponse:
    season = await current_season(repo)
    saved = await teams.get(user.key, season.id)
    name = None
    if body.expected_version is None and saved is None:
        try:
            name = validate_team_name(body.name)
        except InvalidTeamName as exc:
            return error(422, "invalid_team_name", str(exc))
    elif body.expected_version is not None and "name" in body.model_fields_set:
        return error(409, "team_name_locked",
                     "לא ניתן לשנות שם קבוצה בשמירת ההרכב. לקבוצה ללא שם ניתן לשמור שם פעם אחת בנפרד.",
                     current=team_body(saved))
    window, matchdays = await schedule_for(repo, observed, season, now, for_save=True)
    if not window.editable:
        return error(423, "squad_locked" if window.state != "unavailable" else "window_unavailable",
                     window.message, window=window.as_dict())
    # The save is recorded as the entry of the matchday this window belongs to; without a verified deadline
    # and round there is nothing safe to write to (fail closed).
    deadline, window_round = window.closes_at, upcoming_round(window)
    if deadline is None or window_round is None:
        return error(423, "window_unavailable", "לא ניתן לאמת כרגע את מועד הנעילה של המחזור, ולכן עריכת הקבוצה חסומה זמנית.",
                     window=window.as_dict())

    ids = body.squad.player_ids()
    pool = await repo.pool_players_by_id(season.id, ids)
    issues = validate_squad(body.squad, pool, SquadRules.from_season(season.rules))
    if issues:
        return error(422, "invalid_squad", issues[0].message, issues=[i.as_dict() for i in issues])

    # Only players Sport5's team builder offers may be added (app.services.sport5_selection). A player already
    # in the saved squad is kept even if no longer selectable (a saved squad is never changed behind the user's
    # back). The approved snapshot stays valid regardless of its age; only a missing or invalid one blocks
    # additions (fail closed), while captain, lineup and removal changes stay possible.
    already = set(_ids(saved.squad)) if saved is not None else set()
    added = sorted(set(ids) - already)
    selection = await repo.selection(season)
    if added and not selection.available:
        return error(503, "selection_unavailable",
                     "רשימת השחקנים הזמינים לבחירה אינה זמינה כרגע, ולכן לא ניתן להוסיף שחקנים חדשים. אפשר לשנות הרכב וקפטן.",
                     selection=selection.meta())
    blocked = selection.unselectable_ids(added)
    if blocked:
        return error(422, "player_unavailable", "שחקן שאינו זמין לבחירה בפנטזי של ספורט5 אינו יכול להתווסף לקבוצה.",
                     player_ids=blocked)

    # Transfers are counted by the server from player ids against the squad of the user's last locked
    # matchday; nothing the client sends about transfers is used.
    baseline = transfer_baseline(saved, matchdays, now)
    policy = TransferPolicy.for_season(season)
    transfers = transfer_status(body.squad.canonical(), baseline, policy, upcoming_round(window))
    if transfers.rules_unavailable:
        return error(423, "transfer_rules_unavailable",
                     "לא ניתן לאמת כרגע את מספר ההעברות המותר במחזור, ולכן שמירת הקבוצה חסומה זמנית. נסו שוב מאוחר יותר.",
                     window=window.as_dict())
    if transfers.exceeded:
        return error(422, "transfer_limit_exceeded", limit_message(transfers), transfers=transfers.as_dict())

    # The write itself is conditional on the database clock being before this window's lock (and before the
    # deadline recorded in the round's existing entry), so a save that reaches MongoDB late is never committed.
    try:
        if body.expected_version is None:
            team = await teams.create(user.key, season.id, body.squad.canonical(), name, now,
                                      deadline=deadline, round_id=window_round)
        else:
            team = await teams.update(user.key, season.id, body.expected_version, body.squad.canonical(), name, now,
                                      deadline=deadline, round_id=window_round)
    except TeamWriteRefused:
        return error(423, "deadline_passed", "מועד הנעילה של המחזור עבר לפני שהשמירה הושלמה, ולכן הקבוצה לא נשמרה.",
                     window=window.as_dict())
    except TeamVersionConflict:
        current = await teams.get(user.key, season.id)
        return error(409, "version_conflict",
                     "הקבוצה עודכנה בינתיים בחלון או במכשיר אחר. טענו את הגרסה השמורה העדכנית לפני שמירה נוספת.",
                     current=team_body(current))
    return JSONResponse({"season_id": season.id,
                         "team": team_body(team, [], selection.unselectable_ids(ids) if selection.available else []),
                         "window": window.as_dict(),
                         "transfers": transfer_status(team.squad, baseline, policy, upcoming_round(window)).as_dict(),
                         "selection": selection.meta()},
                        headers=NO_STORE)


@router.put("/me/team/name")
async def name_my_team(body: TeamNameIn, user: CurrentUser, _: SameOrigin, repo: Repo, teams: Teams) -> JSONResponse:
    season = await current_season(repo)
    try:
        team = await teams.set_name_once(user.key, season.id, body.name)
    except InvalidTeamName as exc:
        return error(422, "invalid_team_name", str(exc))
    except TeamNotFound:
        return error(404, "team_not_found", "עדיין אין קבוצה שמורה. בחרו שם ושמרו את ההרכב הראשון.")
    except TeamNameLocked:
        return error(409, "team_name_locked", "שם הקבוצה כבר נשמר ולא ניתן לשנות אותו.",
                     current=team_body(await teams.get(user.key, season.id)))
    return JSONResponse({"season_id": season.id, "name": team.name}, headers=NO_STORE)
