"""Read-only HTTP client for Sport5's public fantasy API.

Every response is wrapped as {"result": bool, "error": ..., "data": ...}. On failure Sport5 often
answers HTTP 200 with an HTML page instead (maintenance page, or the SPA for unsupported seasons),
so a non-JSON body is treated as an invalid response rather than parsed.
"""
from __future__ import annotations

from typing import Any, TypeVar

import httpx
from pydantic import TypeAdapter, ValidationError

from .schemas import RawLeague, RawLeagueRound, RawPlayerData, RawTeam, RawTeamWithPlayers

T = TypeVar("T")


class Sport5Error(Exception):
    """Base class for Sport5 integration failures."""


class Sport5UnavailableError(Sport5Error):
    """Sport5 could not be reached, timed out, or answered with a server error."""


class Sport5ResponseError(Sport5Error):
    """Sport5 answered, but not with the expected data (HTML page, error envelope, wrong schema)."""


class Sport5Client:
    def __init__(self, base_url: str, timeout: float, transport: httpx.BaseTransport | None = None):
        self._http = httpx.Client(
            base_url=base_url.rstrip("/") + "/",
            timeout=timeout,
            transport=transport,
            headers={"Accept": "application/json"},
        )

    def close(self) -> None:
        self._http.close()

    def get_leagues(self) -> list[RawLeague]:
        """All Sport5 fantasy competitions with their current season ids."""
        return self._request(list[RawLeague], "GET", "Leagues/GetLeagues")

    def get_league_round(self, season_id: int) -> RawLeagueRound:
        """Season info, squad rules, the current round, all rounds, fixtures and results."""
        return self._request(RawLeagueRound, "GET", "Leagues/Get", params={"seasonId": season_id})

    def get_teams(self, season_id: int) -> list[RawTeam]:
        return self._request(list[RawTeam], "GET", "Players/GetTeams", params={"seasonId": season_id})

    def get_teams_and_players(self, season_id: int) -> list[RawTeamWithPlayers]:
        """Teams with their players, prices, positions and season statistics (~1.6 MB)."""
        return self._request(
            list[RawTeamWithPlayers], "GET", "Players/GetTeamsAndPlayers", params={"seasonId": season_id}
        )

    def get_player_data(self, season_id: int, player_id: int) -> RawPlayerData:
        """One player's season, round and match history plus upcoming games (read-only POST)."""
        return self._request(
            RawPlayerData, "POST", "Players/GetPlayerData", data={"seasonId": season_id, "playerId": player_id}
        )

    def _request(self, model: type[T], method: str, path: str, **kwargs: Any) -> T:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise Sport5UnavailableError(f"{path}: request timed out") from exc
        except httpx.HTTPError as exc:
            raise Sport5UnavailableError(f"{path}: {exc}") from exc

        if response.status_code >= 500:
            raise Sport5UnavailableError(f"{path}: HTTP {response.status_code}")
        if response.status_code >= 400:
            raise Sport5ResponseError(f"{path}: HTTP {response.status_code}")
        if "json" not in response.headers.get("content-type", ""):
            raise Sport5ResponseError(f"{path}: expected JSON, got {response.headers.get('content-type') or 'no content type'}")
        try:
            envelope = response.json()
        except ValueError as exc:
            raise Sport5ResponseError(f"{path}: malformed JSON") from exc

        if not isinstance(envelope, dict) or "data" not in envelope:
            raise Sport5ResponseError(f"{path}: missing response envelope")
        if envelope.get("result") is False:
            raise Sport5ResponseError(f"{path}: upstream error {envelope.get('error')!r}")
        if envelope["data"] is None:
            raise Sport5ResponseError(f"{path}: no data available")
        try:
            return TypeAdapter(model).validate_python(envelope["data"])
        except ValidationError as exc:
            raise Sport5ResponseError(f"{path}: unexpected schema ({exc.error_count()} errors)") from exc
