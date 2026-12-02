"""Test data for squads: the shared validation cases and a small synthetic season (no real data)."""
from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from app.models.fantasy import Fixture, Player, Round
from app.services.squad_rules import SquadRules

SHARED_CASES = json.loads((Path(__file__).parents[3] / "shared" / "squad-validation-cases.json").read_text(encoding="utf-8"))
SEASON_ID = 77


def player(id: int, team_id: int, position: str | None, price: float | None) -> Player:
    return Player(id=id, team_id=team_id, name=f"Player {id}", position=position,
                  position_code={"GK": 1, "DEF": 2, "MID": 3, "FWD": 4}.get(position), price=price, shirt_number=None,
                  image_url=None, injured_status_code=None, expelled_status_code=None, missing_status_code=None,
                  official_points=None, official_stats=None, last_round=None)


def shared_players() -> dict[int, Player]:
    return {p["id"]: player(p["id"], p["team_id"], p["position"], p["price"]) for p in SHARED_CASES["players"]}


def shared_rules(overrides: dict[str, Any] | None = None) -> SquadRules:
    r = {**SHARED_CASES["rules"], **(overrides or {})}
    return SquadRules(r["starters"], {k: tuple(v) for k, v in r["lines"].items()}, r["budget"], r["max_per_club"])


def squad(**patch: Any) -> dict[str, Any]:
    """The shared base squad (valid 4-4-2) with top-level fields replaced."""
    return {**copy.deepcopy(SHARED_CASES["base"]), **copy.deepcopy(patch)}


# --- a synthetic season for API tests: two matchdays, Israel local (naive) kickoffs ----------------------
MD1, MD2 = 701, 702
MD1_KICKOFFS = [datetime(2026, 3, 10, 19, 45), datetime(2026, 3, 10, 22, 0), datetime(2026, 3, 11, 22, 0)]
MD2_KICKOFFS = [datetime(2026, 4, 7, 19, 45), datetime(2026, 4, 8, 22, 0)]


def rounds() -> list[Round]:
    return [Round(id=MD1, index=1, stage_id=None, round_type_code=None, title=None, start=None, end=None, is_current=True),
            Round(id=MD2, index=2, stage_id=None, round_type_code=None, title=None, start=None, end=None, is_current=False)]


def fixture(id: int, round_id: int, kickoff: datetime | None, ended_at: datetime | None = None,
            finished: bool | None = None, status: int | None = None) -> Fixture:
    done = ended_at is not None if finished is None else finished
    return Fixture(id=id, round_id=round_id, team_a_id=1, team_b_id=2, kickoff=kickoff, ended_at=ended_at,
                   status_code=status if status is not None else (6 if done else 1), is_finished=done,
                   team_a_goals=None, team_b_goals=None, team_a_shootout_goals=None, team_b_shootout_goals=None,
                   skip_points_calculation=None)


def scheduled_fixtures(md1_finished: bool = False) -> list[Fixture]:
    out = []
    for i, k in enumerate(MD1_KICKOFFS):
        out.append(fixture(7100 + i, MD1, k, k + timedelta(minutes=115) if md1_finished else None))
    for i, k in enumerate(MD2_KICKOFFS):
        out.append(fixture(7200 + i, MD2, k))
    return out


def seed(db: Any, fixtures: list[Fixture] | None = None, players: dict[int, Player] | None = None) -> None:
    rules = {"starting_budget": 120000000.0, "starters": 11, "reserves": 4, "max_players_per_team": 2,
             "substitutions_per_round": 3, "bonus_types": {},
             "positions": [{"position": p, "position_code": c, "name": p, "min_starters": lo, "max_starters": hi,
                            "min_reserves": 1, "max_reserves": 1}
                           for p, c, lo, hi in [("GK", 1, 1, 1), ("DEF", 2, 3, 5), ("MID", 3, 3, 5), ("FWD", 4, 1, 3)]]}
    db["seasons"].docs[:] = [{"_id": 1, "id": SEASON_ID, "league_id": None, "name": "Test", "is_current": True,
                              "total_rounds": 2, "current_round_id": MD1, "transfer_window_start": None,
                              "transfer_window_end": None, "next_transfer_window_start": None,
                              "next_transfer_window_end": None, "rules": rules, "synced_at": datetime(2026, 1, 1)}]
    db["rounds"].docs[:] = [{"_id": r.id, "season_id": SEASON_ID, **r.model_dump()} for r in rounds()]
    db["fixtures"].docs[:] = [{"_id": f.id, "season_id": SEASON_ID, **f.model_dump()}
                              for f in (fixtures if fixtures is not None else scheduled_fixtures())]
    db["players"].docs[:] = [{"_id": p.id, "season_id": SEASON_ID, "in_pool": True, **p.model_dump(exclude={"portrait_url", "season_stats"})}
                             for p in (players or shared_players()).values()]
