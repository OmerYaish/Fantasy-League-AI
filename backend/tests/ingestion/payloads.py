"""Hand-built Sport5-shaped API payloads and a fake transport for tests (no real Sport5 data)."""
from __future__ import annotations

import json
from typing import Any

import httpx

from app.ingestion.client import Sport5Client

TEAM_A, TEAM_B, TEAM_C = 100, 200, 300
SEASON_ID = 12
PREVIOUS_ROUND, CURRENT_ROUND, NEXT_ROUND = 2, 3, 4


def stats_data(minutes: int = 90, goals: int = 0, starts: int = 1, subs: int = 0) -> str:
    return json.dumps(
        {
            "MinutesPlayed": {"Count": minutes, "Points": 2 if minutes >= 60 else 0},
            "OpenLineup": {"Count": starts, "Points": 0},
            "SubstituteIn": {"Count": subs, "Points": 0},
            "Goals": {"Count": goals, "Points": goals * 5},
            "CleanGames": {"Count": 0, "Points": 0},
        }
    )


def game(
    game_id: int,
    round_id: int,
    team_a: int,
    team_b: int,
    result: dict[str, Any] | None = None,
    status: int | None = None,
    skip_points: bool = False,
) -> dict[str, Any]:
    return {
        "id": game_id,
        "roundId": round_id,
        "teamAId": team_a,
        "teamBId": team_b,
        "teamAName": "A",
        "teamBName": "B",
        "gameStatus": status if status is not None else 6 if result else 1,
        "gameStart": f"2026-10-{10 + game_id:02d}T22:00:00",
        "resultData": json.dumps(result) if result else None,
        "gameEnd": None,
        "skipPointsCalculation": skip_points,
    }


def event(event_type: int, minute: int, player_id: int, team_id: int) -> dict[str, Any]:
    return {"EventTime": minute, "EventExtraTime": None, "EventType": event_type, "EventDesc": "",
            "PlayerId": player_id, "TeamId": team_id, "IsOwnGoal": False}


TEAM_A_FILLERS = list(range(1001, 1011))  # lineup players outside the player pool (no known position)
TEAM_B_FILLERS = list(range(2001, 2011))


def finished_result() -> dict[str, Any]:
    """Team A 2-0 Team B. Player 10 (FWD): 90' + goal + penalty won + yellow = 2+4+2-1 = 7 points.
    Player 11 stays on the bench; player 12 comes on at 60'; player 20 (DEF): 90', conceded 2 = 1 point."""
    return {
        "HostGoals": 2, "GuestGoals": 0, "HostPenalty": 0, "GuestPenalty": 0, "Status": 5, "TotalMinutes": 90,
        "GameEvents": [
            event(1, 30, 10, TEAM_A),
            event(8, 50, 10, TEAM_A),
            event(5, 55, 10, TEAM_A),
            event(1, 80, 1001, TEAM_A),
        ],
        "GameCompositionModel": {
            "Team1": {"Play": [10, *TEAM_A_FILLERS], "Bench": [11, 12]},
            "Team2": {"Play": [20, *TEAM_B_FILLERS], "Bench": []},
            "Subs": [{"PlayerOut": 1010, "PlayerIn": 12, "EventTime": 60, "EventExtraTime": None}],
        },
    }


def leagues() -> list[dict[str, Any]]:
    return [
        {"id": 4, "name": "Other", "urlName": "dreamteam", "currentSeasonId": 10, "active": True},
        {"id": 5, "name": "Fantasy League", "urlName": "fantasyleague", "currentSeasonId": SEASON_ID, "active": True},
    ]


def league_round() -> dict[str, Any]:
    return {
        "id": CURRENT_ROUND,
        "seasonId": SEASON_ID,
        "roundIndex": 1,
        "exchangeStartDate": "2026-10-05T11:00:00",
        "exchangeEndDate": "2026-10-12T19:15:00",  # before the current round's first kickoff
        "nextExchangeStartDate": None,
        "nextExchangeEndDate": None,
        "availableSubstitutions": 3,
        "allowedPlayersForEachTeam": 2,
        "season": {
            "id": SEASON_ID,
            "leagueId": 5,
            "name": "Season 26-27",
            "startingBudget": 120000000.0,
            "totalRounds": 8,
            "isCurrentSeason": True,
            "rulesPage": {"ignored": True},
        },
        "sportTypeBasicConfig": {
            "positions": [
                {"id": 1, "name": "Goalkeeper", "minAllowed": 1, "maxAllowed": 1, "minAllowedReserve": 1, "maxAllowedReserve": 1},
                {"id": 4, "name": "Pioneer", "minAllowed": 1, "maxAllowed": 3, "minAllowedReserve": 1, "maxAllowedReserve": 1},
                {"id": 9, "name": "Mystery", "minAllowed": 0, "maxAllowed": 0},
            ],
            "maximumPlayers": 11,
            "maximumReservePlayers": 4,
            "bonusTypes": {"1": "TripleCaptain", "4": "BenchScore"},
        },
        "games": [
            game(1, PREVIOUS_ROUND, TEAM_A, TEAM_B, finished_result()),
            game(3, NEXT_ROUND, TEAM_C, TEAM_A),
            game(2, CURRENT_ROUND, TEAM_B, TEAM_C),
            # Has live result data but is still in progress: never reconstructed or counted as finished.
            game(6, CURRENT_ROUND, TEAM_A, TEAM_C, finished_result(), status=3),
            # Finished, but Sport5 skips points for it: not reconstructed.
            game(8, CURRENT_ROUND, TEAM_B, TEAM_C, finished_result(), skip_points=True),
        ],
        "teams": [],
        "allRounds": [
            {"id": PREVIOUS_ROUND, "roundType": 0, "stageId": 1, "roundIndex": 1, "startDate": "2026-10-01T19:45:00"},
            {"id": CURRENT_ROUND, "roundType": 0, "stageId": 1, "roundIndex": 2, "startDate": None},
            {"id": NEXT_ROUND, "roundType": 0, "stageId": 1, "roundIndex": 3, "startDate": "2026-11-20T19:45:00"},
        ],
    }


def team(team_id: int) -> dict[str, Any]:
    return {"id": team_id, "name": f"Team {team_id}", "teamLogoPath": None, "teamShirtPath": "shirt.png", "teamPageLink": ""}


def player(player_id: int, team_id: int, position: int, season_points: int | None, starts: int = 1,
           missing_status: int = 0) -> dict[str, Any]:
    """Season stats (when season_points is given) record `starts` full-match starts."""
    has_stats = season_points is not None
    return {
        "id": player_id,
        "teamId": team_id,
        "name": f"Player {player_id}",
        "price": 7000000.0,
        "shirtNumber": None,
        "position": position,
        "imagePath": "img.png",
        "injuredStatus": 0,
        "expelledStatus": 0,
        "missingStatus": missing_status,  # 0 Playing (shown by Sport5), 2 NotInRoster (hidden)
        "lastRoundPlayerStats": (
            {"roundId": PREVIOUS_ROUND, "points": season_points, "seasonPoints": 0, "statsData": stats_data()}
            if has_stats
            else None
        ),
        "lastSeasonPlayerStats": (
            {"points": season_points, "statsData": stats_data(minutes=90 * starts, starts=starts)} if has_stats else None
        ),
        "futureField": "kept",
    }


def teams_and_players() -> list[dict[str, Any]]:
    return [
        {**team(TEAM_A), "players": [player(10, TEAM_A, 4, 7), player(11, TEAM_A, 1, 0, starts=0), player(12, TEAM_A, 7, None)]},
        {**team(TEAM_B), "players": [player(20, TEAM_B, 2, None)]},
        {**team(TEAM_C), "players": None},
    ]


def game_stat(game_id: int, round_id: int, team_a: int, team_b: int, has_played: bool | None, points: int | None) -> dict[str, Any]:
    return {
        "gameId": game_id,
        "playerTeamId": TEAM_A,
        "hasPlayed": has_played,
        "points": points,
        "statsData": None if has_played is None else stats_data(minutes=90 if has_played else 0),
        "game": game(game_id, round_id, team_a, team_b),
    }


def player_data_played() -> dict[str, Any]:
    """Player 10: two appearances (7 points) and one match as an unused substitute."""
    return {
        "player": player(10, TEAM_A, 4, None),
        "seasonStats": {"points": 7, "statsData": stats_data(minutes=180, goals=1)},
        "roundsStats": [
            {"roundId": CURRENT_ROUND, "points": 1, "seasonPoints": 0, "statsData": stats_data()},
            {"roundId": PREVIOUS_ROUND, "points": 6, "seasonPoints": 6, "statsData": stats_data(goals=1)},
        ],
        "gameStats": [
            game_stat(5, CURRENT_ROUND, TEAM_B, TEAM_A, True, 1),
            game_stat(1, PREVIOUS_ROUND, TEAM_A, TEAM_B, True, 6),
            game_stat(4, 1, TEAM_A, TEAM_C, False, 0),
        ],
        "futureGames": [game(7, 6, TEAM_A, TEAM_C), game(3, NEXT_ROUND, TEAM_C, TEAM_A)],
        "timesSelected": 1660,
        "avgPoints": 3.5,
    }


def player_data_unused() -> dict[str, Any]:
    """Player 11: in a matchday squad but never played."""
    return {
        "player": player(11, TEAM_A, 1, None),
        "seasonStats": {"points": 0, "statsData": stats_data(minutes=0)},
        "roundsStats": [{"roundId": PREVIOUS_ROUND, "points": 0, "seasonPoints": 0, "statsData": stats_data(minutes=0)}],
        "gameStats": [game_stat(1, PREVIOUS_ROUND, TEAM_A, TEAM_B, False, 0)],
        "futureGames": None,
        "timesSelected": 19,
        "avgPoints": 0.0,
    }


def envelope(data: Any) -> dict[str, Any]:
    return {"result": True, "error": None, "data": data}


def form(request: httpx.Request) -> dict[str, str]:
    return dict(httpx.QueryParams(request.content.decode()))


def default_routes() -> dict[str, Any]:
    player_data = {"10": player_data_played, "11": player_data_unused}
    return {
        "Leagues/GetLeagues": envelope(leagues()),
        "Leagues/Get": envelope(league_round()),
        "Players/GetTeams": envelope([team(TEAM_A), team(TEAM_B), team(TEAM_C)]),
        "Players/GetTeamsAndPlayers": envelope(teams_and_players()),
        "Players/GetPlayerData": lambda request: envelope(player_data[form(request)["playerId"]]()),
    }


class FakeSport5:
    """Serves canned payloads per API path through httpx.MockTransport and records the requests.

    A route value may be a JSON body, a callable(request) -> JSON body, an httpx.Response, or an
    exception to raise.
    """

    def __init__(self, **overrides: Any):
        self.routes = default_routes()
        self.routes.update({path.replace("__", "/"): value for path, value in overrides.items()})
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        route = self.routes.get(request.url.path.removeprefix("/api/"))
        if route is None:
            return httpx.Response(404, text="not found")
        if isinstance(route, httpx.Response):
            return route
        if isinstance(route, Exception):
            raise route
        return httpx.Response(200, json=route(request) if callable(route) else route)

    def client(self) -> Sport5Client:
        return Sport5Client("https://sport5.test/api", timeout=5, transport=httpx.MockTransport(self.handler))

    def paths(self) -> list[str]:
        return [r.url.path.removeprefix("/api/") for r in self.requests]
