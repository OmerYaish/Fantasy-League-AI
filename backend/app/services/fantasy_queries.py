"""Read-side service for the API: serves synchronized data from MongoDB only (no Sport5 fallback)."""
from __future__ import annotations

import asyncio
from datetime import datetime

from app.models.fantasy import (
    Fixture,
    MatchDetail,
    Player,
    PlayerDetail,
    PlayerStatistics,
    PositionName,
    Season,
    SquadPlayer,
    Team,
    UpcomingFixture,
)
from app.repositories.fantasy import FantasyRepository
from app.services.match_details import build_match_detail
from app.services.portraits import PortraitStore
from app.services.sport5_selection import SelectionUnavailable


class DataNotSyncedError(Exception):
    """The database holds no synchronized season yet."""


NOT_SYNCED = "No season has been synchronized yet. Run: python -m app.cli sync"


class FantasyQueries:
    def __init__(self, repo: FantasyRepository, portraits: PortraitStore | None = None):
        self._repo = repo
        self._portraits = portraits

    async def current_season(self) -> Season:
        season = await self._repo.latest_season()
        if season is None:
            raise DataNotSyncedError(NOT_SYNCED)
        return season

    async def _current_ids(self) -> tuple[int, int | None]:
        """Current season and round ids, for reads that do not need the season's rounds and rules."""
        ids = await self._repo.latest_season_ids()
        if ids is None:
            raise DataNotSyncedError(NOT_SYNCED)
        return ids

    async def teams(self) -> list[Team]:
        return await self._repo.teams((await self._current_ids())[0])

    async def players(self, team_id: int | None = None, position: PositionName | None = None,
                      include_unavailable: bool = False) -> list[Player]:
        """The active player pool: exactly the players selectable in the season's approved Sport5 selection
        snapshot. Raises SelectionUnavailable while that snapshot is missing or invalid (never "everyone").
        `include_unavailable` is the explicit historical/admin view: every stored pool player, each marked with its
        selection status."""
        season = await self.current_season()
        players = await self._repo.players(season.id, team_id=team_id, position=position)
        selection = await self._repo.selection(season)
        if not include_unavailable:
            if not selection.available:
                raise SelectionUnavailable(selection.problem or "missing")
            players = [p for p in players if selection.is_selectable(p.id)]
        registration = await self._repo.eligibility(season.id)
        stats = await self._repo.season_stats(season.id)
        portraits = self._portrait_urls(season.id)
        return [p.model_copy(update={"season_stats": stats.get(p.id), "portrait_url": portraits.get(p.id),
                                     **selection.api_fields(p.id), **registration.api_fields(p.id)}) for p in players]

    async def squad_players(self) -> list[SquadPlayer]:
        """Every stored pool player, selectable or not, each with its selection status: the same players and values
        as `players(include_unavailable=True)`, without statistics."""
        season_id, round_id = await self._current_ids()
        players, selection = await asyncio.gather(
            self._repo.squad_players(season_id), self._repo.selection_of(season_id, round_id))
        portraits = self._portrait_urls(season_id)
        return [p.model_copy(update={"portrait_url": portraits.get(p.id), **selection.api_fields(p.id)}) for p in players]

    async def selection(self) -> dict:
        """Source, round, capture time and freshness of the selection snapshot the player list is based on."""
        return (await self._repo.selection(await self.current_season())).meta()

    def _portrait_urls(self, season_id: int) -> dict[int, str]:
        return self._portraits.urls(season_id) if self._portraits is not None else {}

    async def fixtures(
        self, round_id: int | None = None, team_id: int | None = None, upcoming: bool | None = None
    ) -> list[Fixture]:
        fixtures = await self._repo.fixtures((await self._current_ids())[0])
        if round_id is not None:
            fixtures = [f for f in fixtures if f.round_id == round_id]
        if team_id is not None:
            fixtures = [f for f in fixtures if team_id in (f.team_a_id, f.team_b_id)]
        if upcoming is not None:
            fixtures = [f for f in fixtures if f.is_finished is not upcoming]
        return sorted(fixtures, key=lambda f: (f.kickoff or datetime.max, f.id))

    async def match(self, fixture_id: int) -> MatchDetail | None:
        """None when the fixture is not stored for the current season."""
        season_id = (await self.current_season()).id
        fixture = await self._repo.fixture(season_id, fixture_id)
        if fixture is None:
            return None
        rows = await self._repo.fixture_player_rows(season_id, fixture_id)
        players = await self._repo.players_by_id(season_id, [r["player_id"] for r in rows])
        return build_match_detail(fixture, rows, players)

    async def player(self, player_id: int) -> PlayerDetail | None:
        """None when the player is not stored for the current season.

        Appearances and averages come from reconstructed lineups; official season and round points stay
        authoritative. Sport5's per-match hasPlayed and avgPoints are not synchronized (they need its
        per-player endpoint), so those fields are null.
        """
        season = await self.current_season()
        player = await self._repo.player(season.id, player_id)
        if player is None:
            return None
        stats = (await self._repo.season_stats(season.id, player_id)).get(player_id)
        round_index = {r.id: r.index for r in season.rounds}
        rounds = [
            r.model_copy(update={"round_index": round_index.get(r.round_id)})
            for r in await self._repo.player_rounds(season.id, player_id)
        ]
        fixtures = {f.id: f for f in await self._repo.fixtures(season.id)}
        matches = []
        for m in await self._repo.player_matches(season.id, player_id):
            fixture = fixtures.get(m.fixture_id)
            if fixture is not None and m.team_id is not None:
                opponent = fixture.team_b_id if fixture.team_a_id == m.team_id else fixture.team_a_id
                m = m.model_copy(update={"opponent_team_id": opponent})
            matches.append(m)
        upcoming = await self.fixtures(team_id=player.team_id, upcoming=True)
        # Details stay readable for every stored player, selectable or not.
        selection = await self._repo.selection(season)
        registration = await self._repo.eligibility(season.id)
        return PlayerDetail(
            player=player.model_copy(update={"season_stats": stats, "portrait_url": self._portrait_urls(season.id).get(player.id),
                                             **selection.api_fields(player.id), **registration.api_fields(player.id)}),
            statistics=PlayerStatistics(
                official_points=player.official_points,
                appearances=stats.appearances if stats else None,
                average_points=stats.average_points if stats else None,
                official_average_points=None,
                times_selected=None,
                official_stats=player.official_stats,
                rounds=rounds,
                matches=matches,
            ),
            upcoming_fixtures=[
                UpcomingFixture(
                    fixture=f,
                    opponent_team_id=f.team_b_id if f.team_a_id == player.team_id else f.team_a_id,
                    is_home=f.team_a_id == player.team_id,
                )
                for f in upcoming
            ],
        )
