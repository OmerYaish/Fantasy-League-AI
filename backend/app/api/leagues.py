"""Session-authorized private leagues. No squad, scoring or prediction writes."""
from __future__ import annotations

import logging
import re
import unicodedata
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pymongo.errors import PyMongoError

from app.api.auth import NO_STORE, CurrentUser, Now, SameOrigin, read_only_session
from app.api.rate_limit import LEAGUE_CREATE, LEAGUE_JOIN, enforce, limit_settings
from app.core.config import Settings
from app.api.teams import Repo, current_season
from app.core.database import DatabaseNotConfiguredError
from app.repositories.leagues import CODE_ALPHABET, CODE_LENGTH, LeagueError, LeagueStore, object_id
from app.services.league_standings import standings
from app.services.league_squads import member_squad

log = logging.getLogger(__name__)
ERRORS = {
    "league_not_found": (404, "הליגה או החברות בה אינן זמינות."),
    "team_required": (409, "יש לשמור קבוצה לעונה זו בעמוד הקבוצה שלי לפני הצטרפות לליגה."),
    "idempotency_conflict": (409, "בקשת היצירה כבר שימשה לפרטים אחרים."),
    "member_removed": (403, "הוסרתם מהליגה ולא ניתן להצטרף אליה מחדש."),
    "league_season_closed": (409, "ההזמנה שייכת לעונה אחרת."),
    "admin_required": (403, "פעולה זו זמינה למנהל הליגה בלבד."),
    "admin_cannot_leave": (409, "מנהל הליגה אינו יכול לעזוב כל עוד יש בה חברים נוספים."),
    "cannot_remove_admin": (409, "לא ניתן להסיר את מנהל הליגה."),
    "membership_conflict": (409, "החברות בליגה השתנתה. נסו שוב."),
    "season_unavailable": (503, "לא ניתן לאמת כרגע את העונה הנוכחית."),
    "transactions_unavailable": (503, "מסד הנתונים אינו תומך כרגע בשינוי חברות בטוח."),
    "league_unavailable": (503, "נתוני הליגות אינם זמינים כרגע. נסו שוב מאוחר יותר."),
    "standings_unavailable": (503, "לא ניתן לאמת כרגע את נתוני הטבלה."),
    "standings_locked": (423, "טבלת המחזור זמינה רק לאחר נעילת ההרכבים."),
    "round_not_found": (404, "המחזור אינו קיים בעונת הליגה."),
    "member_not_found": (404, "המשתתף או החברות שלו בליגה אינם זמינים."),
    "round_unlocked": (423, "הרכבי המחזור אינם זמינים לצפייה לפני הנעילה."),
    "squad_not_entered": (404, "לא נשמרה קבוצה זכאית למחזור זה."),
    "squad_unavailable": (503, "לא ניתן לאמת כרגע את ההרכב השמור למחזור."),
}


class LeagueRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                response = await original(request)
            except LeagueError as exc:
                status, message = ERRORS[exc.code]
                response = JSONResponse({"detail": {"code": exc.code, "message": message}}, status_code=status)
            except PyMongoError as exc:
                log.warning("private league database operation failed: %s", type(exc).__name__)
                response = JSONResponse({"detail": {"code": "league_unavailable",
                                                    "message": ERRORS["league_unavailable"][1]}}, status_code=503)
            except RequestValidationError as exc:
                response = await request_validation_exception_handler(request, exc)
            except HTTPException as exc:
                exc.headers = {**(exc.headers or {}), **NO_STORE}
                raise
            response.headers.update(NO_STORE)
            return response

        return handle


router = APIRouter(tags=["leagues"], route_class=LeagueRoute, dependencies=[Depends(read_only_session)])


def database(request: Request) -> Any:
    db = getattr(request.app.state, "db", None)
    if db is None:
        raise DatabaseNotConfiguredError("MONGODB_URI is not set")
    return db


def get_leagues(request: Request) -> LeagueStore:
    return LeagueStore(database(request))


Leagues = Annotated[LeagueStore, Depends(get_leagues)]
Limits = Annotated[Settings, Depends(limit_settings)]


async def create_limit(request: Request, user: CurrentUser, limits: Limits) -> None:
    await enforce(request, LEAGUE_CREATE, limits, f"user:{user.key}")


async def join_limit(request: Request, user: CurrentUser, limits: Limits) -> None:
    await enforce(request, LEAGUE_JOIN, limits, f"user:{user.key}")


def _controls(value: str) -> bool:
    return any(unicodedata.category(c) == "Cc" or c in "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
               for c in value)


class CreateLeagueIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=400)
    description: str | None = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def name_valid(cls, value: str) -> str:
        name = " ".join(value.split())
        if _controls(value) or not 3 <= len(name) <= 40 or not any(c.isalnum() for c in name):
            raise ValueError("name must contain 3-40 characters, a letter or digit, and no control characters")
        return name

    @field_validator("description")
    @classmethod
    def description_valid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = " ".join(value.split())
        if _controls(value.replace("\n", " ").replace("\r", " ").replace("\t", " ")) or len(normalized) > 200:
            raise ValueError("description must contain at most 200 characters and no control characters")
        return normalized or None


class JoinLeagueIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(max_length=100)

    @field_validator("code")
    @classmethod
    def code_valid(cls, value: str) -> str:
        code = re.sub(r"[\s-]", "", value).upper()
        if len(code) != CODE_LENGTH or any(c not in CODE_ALPHABET for c in code):
            raise ValueError("invalid invitation code")
        return code


def league_body(doc: dict[str, Any], user_id: Any) -> dict[str, Any]:
    admin = doc["owner_id"] == user_id
    return {"id": str(doc["_id"]), "season_id": doc["season_id"], "name": doc["name"],
            "description": doc["description"], "type": "private", "status": doc["status"],
            "participant_count": doc["member_count"], "is_admin": admin,
            **({"invite_code": doc["invite_code"]} if admin and doc["status"] == "active" else {})}


@router.get("/me/leagues")
async def my_leagues(user: CurrentUser, store: Leagues, repo: Repo, season_id: int | None = None) -> JSONResponse:
    season = season_id if season_id is not None else (await current_season(repo)).id
    return JSONResponse({"season_id": season, "leagues": [league_body(d, user.key) for d in await store.mine(user.key, season)]})


@router.post("/leagues", dependencies=[Depends(create_limit)])
async def create_league(body: CreateLeagueIn, user: CurrentUser, _: SameOrigin, store: Leagues, repo: Repo,
                        now: Now, idempotency_key: Annotated[UUID, Header()]) -> JSONResponse:
    season = await current_season(repo)
    league, created = await store.create(user.key, season.id, body.name, body.description, str(idempotency_key), now)
    return JSONResponse({"league": league_body(league, user.key)}, status_code=201 if created else 200)


@router.post("/leagues/join", dependencies=[Depends(join_limit)])
async def join_league(body: JoinLeagueIn, user: CurrentUser, _: SameOrigin, store: Leagues, repo: Repo,
                      now: Now) -> JSONResponse:
    league = await store.join(user.key, (await current_season(repo)).id, body.code, now)
    return JSONResponse({"league": league_body(league, user.key)})


@router.get("/leagues/{league_id}")
async def league_details(league_id: str, user: CurrentUser, store: Leagues) -> JSONResponse:
    league = await store.authorized(object_id(league_id), user.key)
    members = await store.roster(league)
    ids = [m["user_id"] for m in members]
    users = {u["_id"]: u for u in await store.db["users"].find({"_id": {"$in": ids}},
                                                             {"display_name": 1}).to_list()}
    teams = {t["user_id"]: t for t in await store.db["fantasy_teams"].find(
        {"user_id": {"$in": ids}, "season_id": league["season_id"], "version": {"$gt": 0}},
        {"user_id": 1, "name": 1}).to_list()}
    return JSONResponse({"league": league_body(league, user.key), "members": [
        {"member_id": str(m["_id"]), "manager_name": users.get(m["user_id"], {}).get("display_name"),
         "team_name": teams.get(m["user_id"], {}).get("name"), "is_admin": m["user_id"] == league["owner_id"],
         "is_current_user": m["user_id"] == user.key} for m in members]})


@router.get("/leagues/{league_id}/standings")
async def overall_standings(league_id: str, user: CurrentUser, store: Leagues, now: Now) -> JSONResponse:
    return JSONResponse(await standings(store, object_id(league_id), user.key, now))


@router.get("/leagues/{league_id}/rounds/{round_id}/standings")
async def round_standings(league_id: str, round_id: int, user: CurrentUser, store: Leagues, now: Now) -> JSONResponse:
    return JSONResponse(await standings(store, object_id(league_id), user.key, now, round_id))


@router.get("/leagues/{league_id}/members/{member_id}/rounds/{round_id}/squad")
async def historical_squad(league_id: str, member_id: str, round_id: int, season_id: int,
                           user: CurrentUser, store: Leagues, now: Now) -> JSONResponse:
    return JSONResponse(await member_squad(store, object_id(league_id), user.key, object_id(member_id),
                                          season_id, round_id, now))


@router.delete("/leagues/{league_id}/members/me", status_code=204)
async def leave_league(league_id: str, user: CurrentUser, _: SameOrigin, store: Leagues, now: Now) -> Response:
    await store.leave(object_id(league_id), user.key, now)
    return Response(status_code=204)


@router.delete("/leagues/{league_id}/members/{member_id}", status_code=204)
async def remove_member(league_id: str, member_id: str, user: CurrentUser, _: SameOrigin, store: Leagues,
                        now: Now) -> Response:
    await store.remove(object_id(league_id), user.key, object_id(member_id), now)
    return Response(status_code=204)
