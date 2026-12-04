"""Synthetic Sport5 payloads (no real data) and a fake client for official-points tests."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from app.ingestion.client import Sport5ResponseError
from app.ingestion.schemas import RawLeagueRound, RawPlayerData, RawTeamWithPlayers

NATIVE = ["MinutesPlayed", "OpenLineup", "SubstituteIn", "SubstituteOut", "Goals", "OwnGoals", "Assists", "YellowCards",
          "RedCards", "PenaltiesStopped", "PenaltiesMissed", "CausedPenalty", "FailedForPenalty", "GoalsAbsorbed", "CleanGames"]
POSITION_CODE = {"GK": 1, "DEF": 2, "MID": 3, "FWD": 4}


def stats(**components: tuple[int | None, int | None]) -> dict[str, dict[str, Any]]:
    """A full Sport5 statsData object: every category Count 0 / Points 0 unless given as (count, points)."""
    out: dict[str, dict[str, Any]] = {name: {"Count": 0, "Points": 0} for name in NATIVE}
    for name, (count, points) in components.items():
        out[name] = {"Count": count, "Points": points}
    return out


def played(minutes: int = 90, started: bool = True, **components: tuple[int | None, int | None]) -> dict[str, dict[str, Any]]:
    return stats(MinutesPlayed=(minutes, 2 if minutes >= 60 else 1), OpenLineup=(1 if started else 0, 0),
                 SubstituteIn=(0 if started else 1, 0), **components)


def unused() -> dict[str, dict[str, Any]]:
    return stats()  # listed for the match, OpenLineup and SubstituteIn both 0


def total(native: dict[str, dict[str, Any]]) -> int:
    return sum(c["Points"] for c in native.values())


def sheet(a_play: list[int], b_play: list[int], a_bench: list[int] = (), b_bench: list[int] = (),
          subs: list[tuple[int, int]] = ()) -> dict[str, Any]:
    """A GameCompositionModel: Team1 = teamA, Team2 = teamB; subs are (out, in) pairs."""
    return {"Team1": {"Play": list(a_play), "Bench": list(a_bench)}, "Team2": {"Play": list(b_play), "Bench": list(b_bench)},
            "Subs": [{"PlayerOut": o, "PlayerIn": i, "EventTime": 60} for o, i in subs]}


def game(gid: int, rid: int, a: int, b: int, start: datetime, finished: bool = True, skip: bool = False,
         composition: dict[str, Any] | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {"HostGoals": 1, "GuestGoals": 0, "Status": 6}
    if composition is not None:
        result["GameCompositionModel"] = composition
    return {"id": gid, "roundId": rid, "teamAId": a, "teamBId": b, "gameStatus": 6 if finished else 1,
            "gameStart": start.isoformat(), "gameEnd": (start + timedelta(minutes=110)).isoformat() if finished else None,
            "resultData": json.dumps(result) if finished else None,
            "skipPointsCalculation": skip}


def league(season_id: int, games: list[dict[str, Any]], round_ids: list[int]) -> RawLeagueRound:
    return RawLeagueRound.model_validate({"id": round_ids[0], "seasonId": season_id, "season": {"id": season_id},
                                          "games": games, "allRounds": [{"id": r} for r in round_ids]})


def raw_player(pid: int, team: int, position: str, last: tuple[int, int | None, dict | None] | None) -> dict[str, Any]:
    out: dict[str, Any] = {"id": pid, "teamId": team, "name": f"P{pid}", "position": POSITION_CODE[position]}
    if last is not None:
        rid, points, native = last
        out["lastRoundPlayerStats"] = {"roundId": rid, "points": points, "seasonPoints": points,
                                       "statsData": json.dumps(native) if native is not None else None}
    return out


def teams(players: list[dict[str, Any]]) -> list[RawTeamWithPlayers]:
    by_team: dict[int, list[dict[str, Any]]] = {}
    for p in players:
        by_team.setdefault(p["teamId"], []).append(p)
    return [RawTeamWithPlayers.model_validate({"id": t, "players": ps}) for t, ps in sorted(by_team.items())]


def detail(pid: int, team: int, position: str, rounds: dict[int, tuple[int, dict, list[tuple[int, bool, int]]]]) -> RawPlayerData:
    """rounds: round id -> (points, statsData, [(game id, hasPlayed, points)])."""
    rows, games = [], []
    for rid, (points, native, gs) in rounds.items():
        rows.append({"roundId": rid, "points": points, "seasonPoints": 0, "statsData": json.dumps(native)})
        for gid, has_played, gpoints in gs:
            games.append({"gameId": gid, "playerTeamId": team, "hasPlayed": has_played, "points": gpoints,
                          "statsData": json.dumps(native), "game": {"id": gid, "roundId": rid, "teamAId": team, "teamBId": team + 1}})
    return RawPlayerData.model_validate({"player": {"id": pid, "teamId": team, "position": POSITION_CODE[position]},
                                         "roundsStats": rows, "gameStats": games})


class FakeSport5:
    """Records every call; `fail` maps a method name to errors raised on its next calls."""

    def __init__(self, league_round: RawLeagueRound, bulk: list[RawTeamWithPlayers], details: dict[int, RawPlayerData]):
        self.league_round, self.bulk, self.details = league_round, bulk, details
        self.calls: list[tuple[str, Any]] = []
        self.fail: dict[str, list[Exception]] = {}

    def _maybe_fail(self, name: str) -> None:
        if self.fail.get(name):
            raise self.fail[name].pop(0)

    def get_league_round(self, season_id: int) -> RawLeagueRound:
        self.calls.append(("Leagues/Get", season_id))
        self._maybe_fail("league")
        return self.league_round

    def get_teams_and_players(self, season_id: int) -> list[RawTeamWithPlayers]:
        self.calls.append(("Players/GetTeamsAndPlayers", season_id))
        self._maybe_fail("bulk")
        return self.bulk

    def get_player_data(self, season_id: int, player_id: int) -> RawPlayerData:
        self.calls.append(("Players/GetPlayerData", player_id))
        self._maybe_fail("detail")
        if player_id not in self.details:
            raise Sport5ResponseError("Players/GetPlayerData: expected JSON, got text/html")
        return self.details[player_id]

    def count(self, name: str) -> int:
        return sum(1 for n, _ in self.calls if n == name)
