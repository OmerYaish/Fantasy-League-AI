"""The signed-in user's saved squad, and the public squad-editing window.

GET  /api/transfer-window  public: whether squads can be changed now (server time, approved lock rules)
GET  /api/me/team          the user's saved squad for the current season, or `team: null`
PUT  /api/me/team          create or update it: same-origin, server-validated, version-checked, lock-enforced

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
from app.repositories.teams import TeamRecord, TeamStore, TeamVersionConflict
from app.services.fantasy_queries import DataNotSyncedError
from app.services.squad_rules import SquadIn, SquadRules, validate_squad
from app.services.squad_window import SquadWindow, squad_window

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


Repo = Annotated[FantasyRepository, Depends(get_repo)]
Teams = Annotated[TeamStore, Depends(get_team_store)]


# --- helpers ------------------------------------------------------------------------------------------
async def current_season(repo: FantasyRepository) -> Season:
    season = await repo.latest_season()
    if season is None:
        raise DataNotSyncedError("No season has been synchronized yet.")
    return season


async def window_for(repo: FantasyRepository, season: Season, now) -> SquadWindow:
    return squad_window(season.rounds, await repo.fixtures(season.id), now)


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
async def transfer_window(repo: Repo, now: Now) -> JSONResponse:
    season = await current_season(repo)
    window = await window_for(repo, season, now)
    return JSONResponse({"season_id": season.id, "server_time": now.isoformat(), "window": window.as_dict()},
                        headers=NO_STORE)


@router.get("/me/team")
async def my_team(user: CurrentUser, repo: Repo, teams: Teams, now: Now) -> JSONResponse:
    season = await current_season(repo)
    team = await teams.get(user.key, season.id)
    unavailable: list[int] = []
    if team is not None:
        # A saved squad is returned as saved: changed prices or metadata never invalidate it on load.
        ids = _ids(team.squad)
        pool = await repo.pool_players_by_id(season.id, ids)
        unavailable = sorted(set(ids) - set(pool))
    window = await window_for(repo, season, now)
    return JSONResponse({"season_id": season.id, "team": team_body(team, unavailable), "window": window.as_dict()},
                        headers=NO_STORE)


@router.put("/me/team")
async def save_my_team(body: TeamSaveIn, user: CurrentUser, _: SameOrigin, repo: Repo, teams: Teams, now: Now) -> JSONResponse:
    season = await current_season(repo)
    window = await window_for(repo, season, now)
    if not window.editable:
        return error(423, "squad_locked" if window.state != "unavailable" else "window_unavailable",
                     window.message, window=window.as_dict())

    ids = body.squad.player_ids()
    pool = await repo.pool_players_by_id(season.id, ids)
    issues = validate_squad(body.squad, pool, SquadRules.from_season(season.rules))
    if issues:
        return error(422, "invalid_squad", issues[0].message, issues=[i.as_dict() for i in issues])

    name = (body.name or "").strip() or None
    try:
        if body.expected_version is None:
            team = await teams.create(user.key, season.id, body.squad.canonical(), name, now)
        else:
            team = await teams.update(user.key, season.id, body.expected_version, body.squad.canonical(), name, now)
    except TeamVersionConflict:
        current = await teams.get(user.key, season.id)
        return error(409, "version_conflict",
                     "הקבוצה עודכנה בינתיים בחלון או במכשיר אחר. טענו את הגרסה השמורה העדכנית לפני שמירה נוספת.",
                     current=team_body(current))
    return JSONResponse({"season_id": season.id, "team": team_body(team), "window": window.as_dict()}, headers=NO_STORE)
