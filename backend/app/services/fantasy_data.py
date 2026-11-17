"""Fantasy data access: resolves the current season and serves normalized Sport5 data.

Upstream responses are cached in memory for a short TTL so page loads do not refetch Sport5's
~1.6 MB player list on every request.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from typing import Any, TypeVar

from app.ingestion import normalize
from app.ingestion.client import Sport5Client, Sport5ResponseError
from app.ingestion.schemas import RawGame, RawLeagueRound, RawPlayer
from app.models.fantasy import Fixture, Player, PlayerDetail, PositionName, Season, Team

T = TypeVar("T")


class FantasyDataService:
    def __init__(
        self,
        client: Sport5Client,
        league_id: int,
        season_id: int | None = None,
        cache_ttl_seconds: float = 0.0,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._client = client
        self._league_id = league_id
        self._season_id = season_id
        self._ttl = cache_ttl_seconds
        self._clock = clock
        self._cache: dict[tuple[Any, ...], tuple[float, Any]] = {}

    def current_season_id(self) -> int:
        if self._season_id is not None:
            return self._season_id
        leagues = self._cached(("leagues",), self._client.get_leagues)
        league = next((league for league in leagues if league.id == self._league_id), None)
        if league is None or league.current_season_id is None:
            raise Sport5ResponseError(f"League {self._league_id} or its current season is not listed by Sport5")
        return league.current_season_id

    def season(self) -> Season:
        return normalize.season(self._league_round())

    def teams(self) -> list[Team]:
        season_id = self.current_season_id()
        return [normalize.team(t) for t in self._cached(("teams", season_id), lambda: self._client.get_teams(season_id))]

    def league_teams(self) -> list[Team]:
        """Teams as listed by Leagues/Get, which (unlike Players/GetTeams) also works for past seasons."""
        return [normalize.team(t) for t in self._league_round().teams or []]

    def fixtures(
        self, round_id: int | None = None, team_id: int | None = None, upcoming: bool | None = None
    ) -> list[Fixture]:
        fixtures = [normalize.fixture(g) for g in self._league_round().games or []]
        if round_id is not None:
            fixtures = [f for f in fixtures if f.round_id == round_id]
        if team_id is not None:
            fixtures = [f for f in fixtures if team_id in (f.team_a_id, f.team_b_id)]
        if upcoming is not None:
            fixtures = [f for f in fixtures if f.is_finished is not upcoming]
        return sorted(fixtures, key=lambda f: (f.kickoff or datetime.max, f.id))

    def completed_games(self) -> list[RawGame]:
        """Finished games that count for fantasy points (Sport5's skipPointsCalculation games excluded)."""
        return [g for g in self._league_round().games or [] if normalize.is_finished(g) and not g.skip_points_calculation]

    def players(self, team_id: int | None = None, position: PositionName | None = None) -> list[Player]:
        players = [normalize.player(p) for p in self._raw_players().values()]
        if team_id is not None:
            players = [p for p in players if p.team_id == team_id]
        if position is not None:
            players = [p for p in players if p.position == position]
        return players

    def player(self, player_id: int) -> PlayerDetail | None:
        """None when the player is not in the current season's player list."""
        listed = self._raw_players().get(player_id)
        if listed is None:
            return None
        season_id = self.current_season_id()
        raw = self._cached(
            ("player", season_id, player_id), lambda: self._client.get_player_data(season_id, player_id)
        )
        return normalize.player_detail(listed, raw)

    def _league_round(self) -> RawLeagueRound:
        season_id = self.current_season_id()
        return self._cached(("league_round", season_id), lambda: self._client.get_league_round(season_id))

    def _raw_players(self) -> dict[int, RawPlayer]:
        season_id = self.current_season_id()
        teams = self._cached(("players", season_id), lambda: self._client.get_teams_and_players(season_id))
        return {p.id: p for t in teams for p in t.players or []}

    def _cached(self, key: tuple[Any, ...], fetch: Callable[[], T]) -> T:
        now = self._clock()
        hit = self._cache.get(key)
        if hit is not None and hit[0] > now:
            return hit[1]
        value = fetch()
        if self._ttl > 0:
            self._cache[key] = (now + self._ttl, value)
        return value
