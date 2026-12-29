from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.config import settings
from app.core.database import DatabaseNotConfiguredError
from app.models.fantasy import Fixture, MatchDetail, Player, PlayerDetail, PositionName, Season, SquadPlayer, Team
from app.repositories.fantasy import FantasyRepository
from app.services.fantasy_queries import FantasyQueries
from app.services.portraits import PortraitStore
from app.services.sport5_selection import SelectionUnavailable

router = APIRouter()
portrait_store = PortraitStore(settings.uefa_portraits_dir, settings.portraits_enabled)


def get_queries(request: Request) -> FantasyQueries:
    db = request.app.state.db
    if db is None:
        raise DatabaseNotConfiguredError("MONGODB_URI is not set")
    return FantasyQueries(FantasyRepository(db), portrait_store)


Queries = Annotated[FantasyQueries, Depends(get_queries)]


@router.get("/seasons/current")
async def current_season(queries: Queries) -> Season:
    return await queries.current_season()


@router.get("/teams")
async def teams(queries: Queries) -> list[Team]:
    return await queries.teams()


@router.get("/players")
async def players(queries: Queries, team_id: int | None = None, position: PositionName | None = None,
                  include_unavailable: bool = False) -> list[Player]:
    """Players Sport5's team builder currently lets users pick. `include_unavailable=true` explicitly adds every
    other stored pool player (marked `selectable: false` with its `selection_status`), for history, admin and
    saved-squad display. 503 `selection_unavailable` while the approved Sport5 selection is missing or invalid."""
    try:
        return await queries.players(team_id=team_id, position=position, include_unavailable=include_unavailable)
    except SelectionUnavailable as exc:
        raise HTTPException(status_code=503, detail={
            "code": "selection_unavailable", "error": str(exc),
            "message": "The approved Sport5 player selection is missing or invalid; run the selection refresh."}) from exc


@router.get("/squad-players")
async def squad_players(queries: Queries) -> list[SquadPlayer]:
    """Every stored pool player for the My Team page, each marked `selectable` with its `selection_status`: the
    players of `/players?include_unavailable=true` without their statistics (`/players/{id}` has those)."""
    return await queries.squad_players()


@router.get("/selection")
async def selection(queries: Queries) -> dict:
    """The approved Sport5 selection behind the player list: snapshot id, round and capture time (informational),
    counts, and `available` / `error` (false / the reason when it is missing or invalid)."""
    return await queries.selection()


@router.get("/players/{player_id}")
async def player(player_id: int, queries: Queries) -> PlayerDetail:
    detail = await queries.player(player_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Player {player_id} not found in the current season")
    return detail


@router.get("/fixtures")
async def fixtures(
    queries: Queries, round_id: int | None = None, team_id: int | None = None, upcoming: bool | None = None
) -> list[Fixture]:
    return await queries.fixtures(round_id=round_id, team_id=team_id, upcoming=upcoming)


@router.get("/fixtures/{fixture_id}")
async def fixture(fixture_id: int, queries: Queries) -> MatchDetail:
    detail = await queries.match(fixture_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Fixture {fixture_id} not found in the current season")
    return detail
