"""Hand-built Sport5-shaped game records for tests (no real Sport5 data)."""
from __future__ import annotations

import json
from typing import Any

from app.scoring import Position

TEAM_A, TEAM_B = 100, 200
A_STARTERS = list(range(1, 12))  # 1 = GK, 2-5 DEF, 6-9 MID, 10-11 FWD
A_BENCH = [12, 13, 14, 15]  # 12 GK, 13 DEF, 14 MID, 15 FWD
B_STARTERS = list(range(21, 32))  # 21 = GK, 22-25 DEF, 26-29 MID, 30-31 FWD
B_BENCH = [32, 33, 34, 35]


def _positions() -> dict[int, Position]:
    pos: dict[int, Position] = {}
    for gk, defs, mids, fwds, bench in ((1, range(2, 6), range(6, 10), (10, 11), (12, 13, 14, 15)),
                                        (21, range(22, 26), range(26, 30), (30, 31), (32, 33, 34, 35))):
        pos[gk] = Position.GK
        pos.update({p: Position.DEF for p in defs})
        pos.update({p: Position.MID for p in mids})
        pos.update({p: Position.FWD for p in fwds})
        pos.update(dict(zip(bench, (Position.GK, Position.DEF, Position.MID, Position.FWD))))
    return pos


POSITIONS = _positions()


def event(event_type: int, minute: int, player: int, team: int, own_goal: bool = False,
          extra: int | None = None) -> dict[str, Any]:
    return {"EventTime": minute, "EventExtraTime": extra, "EventType": event_type, "EventDesc": "",
            "PlayerId": player, "TeamId": team, "IsOwnGoal": own_goal}


def sub(out: int, inn: int, minute: int) -> dict[str, Any]:
    return {"PlayerOut": out, "PlayerIn": inn, "EventTime": minute, "EventExtraTime": None}


def game(events: list[dict[str, Any]] = (), subs: list[dict[str, Any]] = (), total_minutes: int = 90,
         a_starters: list[int] = A_STARTERS, a_bench: list[int] = A_BENCH,
         b_starters: list[int] = B_STARTERS, b_bench: list[int] = B_BENCH,
         game_id: int = 1, round_id: int = 10, encode: bool = True) -> dict[str, Any]:
    result = {
        "HostGoals": 0, "HostPenalty": 0, "GuestGoals": 0, "GuestPenalty": 0, "Status": 5,
        "TotalMinutes": total_minutes, "GameEvents": list(events),
        "GameCompositionModel": {"Team1": {"Play": a_starters, "Bench": a_bench},
                                 "Team2": {"Play": b_starters, "Bench": b_bench}, "Subs": list(subs)},
    }
    return {"id": game_id, "roundId": round_id, "teamAId": TEAM_A, "teamBId": TEAM_B, "gameStatus": 6,
            "resultData": json.dumps(result) if encode else result}
