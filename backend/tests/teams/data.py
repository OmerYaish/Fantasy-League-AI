"""Test data for squads: the shared validation cases and a small synthetic season (no real data)."""
from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from app.models.fantasy import Fixture, Player, Round
from app.services.sport5_selection import statuses_checksum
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


# --- a four-matchday season for lock and transfer tests -----------------------------------------------------
LEAGUE = [801, 802, 803, 804]
SPARES = {3: (11, "GK"), 15: (12, "DEF"), 16: (13, "DEF"), 26: (14, "MID"), 27: (15, "MID"), 33: (16, "FWD"), 34: (17, "FWD")}


def league_rounds() -> list[Round]:
    return [Round(id=rid, index=i + 1, stage_id=None, round_type_code=None, title=None, start=None, end=None,
                  is_current=i == 0) for i, rid in enumerate(LEAGUE)]


def league_kickoffs(i: int) -> list[datetime]:
    day = datetime(2026, 9, 16) + timedelta(days=14 * i)
    return [day.replace(hour=19, minute=45), day.replace(hour=22, minute=0)]


def league_fixtures(postponed: int | None = None) -> list[Fixture]:
    """Every match is reported final at kickoff + 115 minutes, which only counts once that time has passed
    (squad_window ignores future end times), so the same fixtures serve any test clock. `postponed`: the
    matchday index (0-based) whose last match has no final result."""
    out = []
    for i, rid in enumerate(LEAGUE):
        for j, k in enumerate(league_kickoffs(i)):
            done = not (postponed == i and j == 1)
            out.append(fixture(8000 + 10 * i + j, rid, k, k + timedelta(minutes=115) if done else None))
    return out


def league_players() -> dict[int, Player]:
    players = shared_players()
    players.update({pid: player(pid, team, pos, 4_000_000.0) for pid, (team, pos) in SPARES.items()})
    return players


def swap(sq: dict[str, Any], old: int, new: int) -> dict[str, Any]:
    """The squad with player `old` replaced by `new` in the same slot (captaincy follows the slot)."""
    out = copy.deepcopy(sq)
    for line in out["starters"].values():
        line[:] = [new if pid == old else pid for pid in line]
    out["bench"] = {k: new if v == old else v for k, v in out["bench"].items()}
    for key in ("captain_id", "vice_captain_id"):
        if out[key] == old:
            out[key] = new
    return out


def seed(db: Any, fixtures: list[Fixture] | None = None, players: dict[int, Player] | None = None,
         season_rounds: list[Round] | None = None, selectable: set[int] | None = None) -> None:
    """`selectable`: the approved Sport5 selection snapshot's selectable players (default: every seeded player).
    The snapshot is dated 2026-01-01: its age never matters."""
    rules = {"starting_budget": 120000000.0, "starters": 11, "reserves": 4, "max_players_per_team": 2,
             "substitutions_per_round": 3, "bonus_types": {},
             "positions": [{"position": p, "position_code": c, "name": p, "min_starters": lo, "max_starters": hi,
                            "min_reserves": 1, "max_reserves": 1}
                           for p, c, lo, hi in [("GK", 1, 1, 1), ("DEF", 2, 3, 5), ("MID", 3, 3, 5), ("FWD", 4, 1, 3)]]}
    db["seasons"].docs[:] = [{"_id": 1, "id": SEASON_ID, "league_id": None, "name": "Test", "is_current": True,
                              "total_rounds": len(season_rounds or rounds()), "current_round_id": (season_rounds or rounds())[0].id, "transfer_window_start": None,
                              "transfer_window_end": None, "next_transfer_window_start": None,
                              "next_transfer_window_end": None, "rules": rules, "synced_at": datetime(2026, 1, 1)}]
    db["rounds"].docs[:] = [{"_id": r.id, "season_id": SEASON_ID, **r.model_dump()} for r in (season_rounds or rounds())]
    db["fixtures"].docs[:] = [{"_id": f.id, "season_id": SEASON_ID, **f.model_dump()}
                              for f in (fixtures if fixtures is not None else scheduled_fixtures())]
    db["players"].docs[:] = [{"_id": p.id, "season_id": SEASON_ID, "in_pool": True, **p.model_dump(exclude={"portrait_url", "season_stats"})}
                             for p in (players or shared_players()).values()]
    pool = sorted((players or shared_players()))
    chosen = sorted(set(pool) if selectable is None else selectable)
    db["sport5_selection"].docs[:] = [{
        "_id": "selection", "season_id": SEASON_ID, "round_id": (season_rounds or rounds())[0].id,
        "captured_at": datetime(2026, 1, 1), "rule_version": "sport5_team_builder_v1", "source": "test", "written_by": "test",
        "selectable_ids": chosen, "not_in_roster_ids": [p for p in pool if p not in chosen], "club_not_in_round_ids": [],
        "counts": {}, "snapshot_id": "test"}]
    approve(db)


def approve(db: Any) -> None:
    """Recompute the seeded snapshot's checksum after a test edits its id lists (a valid, approved snapshot)."""
    for doc in db["sport5_selection"].docs:
        doc["statuses_sha256"] = statuses_checksum(doc)
