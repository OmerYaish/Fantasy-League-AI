"""Recommended players for one empty squad slot (the Add Player panel's "שחקנים מומלצים").

A player-selection assistant only: it ranks candidates; the user still chooses, through the same add action as the
regular list, and the save path validates everything again (app/api/teams.py). Nothing here writes anything.

A candidate is recommended only if adding him to the clicked slot is legal now AND the squad can still be completed
legally afterwards, under the season's own rules (`SquadRules.from_season`: Sport5's budget, its per-stage club
limit `max_players_per_team`, starters and line limits). The checks mirror the client's add action
(frontend/src/lib/squad.ts `addPlayer`: additionError + lineupError) and add the completion check the client does
not make:
  - the slot: a bench slot takes only its own position and must be empty; a pitch slot takes the clicked line's
    position, the XI must not be full and the line must stay at or below its maximum with every line minimum still
    reachable;
  - the player: in the season's pool, selectable in the approved Sport5 selection, with a position and a price,
    not already in the squad;
  - budget: price <= budget - cost of the current squad;
  - club: fewer than `max_per_club` squad players from his club;
  - completion: some legal formation (from the line limits) and some choice of pool players fills every remaining
    starter and bench slot within the remaining budget and the club limits (exact: the cheapest completion).
Candidates are ranked by the model's expected points, highest first, ties by player id; the values never leave the
server.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from itertools import product
from typing import Iterable, Literal, Mapping, Sequence

from app.models.fantasy import Player
from app.services.squad_rules import POSITIONS, SquadIn, SquadRules

MAX_RECOMMENDATIONS = 5
SlotKind = Literal["starter", "bench"]


@dataclass(frozen=True)
class Slot:
    kind: SlotKind
    position: str


@dataclass(frozen=True)
class Candidate:
    """A pool player as the legality checks see him (stored values only, never the client's)."""
    id: int
    position: str
    price: int
    club: int


def candidates_from(players: Iterable[Player], selectable: set[int]) -> dict[int, Candidate]:
    """Pool players that may be added at all: selectable, with a position and a price."""
    return {p.id: Candidate(p.id, p.position, int(round(p.price)), p.team_id) for p in players
            if p.id in selectable and p.position is not None and p.price is not None}


def formations(rules: SquadRules) -> list[dict[str, int]]:
    """Every starting-line split the season's line limits allow (11 starters: 3-4-3 ... 5-4-1)."""
    ranges = [range(rules.lines[p][0], rules.lines[p][1] + 1) for p in POSITIONS]
    return [dict(zip(POSITIONS, counts)) for counts in product(*ranges) if sum(counts) == rules.starters]


def min_completion_cost(need: Mapping[str, int], taken: set[int], club_counts: Counter, pool: Sequence[Candidate],
                        max_per_club: int) -> int | None:
    """Exact minimum total price of filling `need` (players per position) from `pool`, within the club limits given
    the squad's current club counts; None when impossible. A greedy lower bound and a greedy feasible upper bound
    decide most cases; otherwise a small integer program decides."""
    need = {pos: n for pos, n in need.items() if n > 0}
    if not need:
        return 0
    free = [c for c in pool if c.id not in taken and club_counts[c.club] < max_per_club and c.position in need]
    by_pos = {pos: sorted((c for c in free if c.position == pos), key=lambda c: (c.price, c.id)) for pos in need}
    if any(len(by_pos[pos]) < n for pos, n in need.items()):
        return None
    lower = sum(c.price for pos, n in need.items() for c in by_pos[pos][:n])
    left, used, upper = dict(need), Counter(), 0
    for c in sorted(free, key=lambda c: (c.price, c.id)):
        if left[c.position] and club_counts[c.club] + used[c.club] < max_per_club:
            left[c.position] -= 1
            used[c.club] += 1
            upper += c.price
    if not any(left.values()) and upper == lower:
        return lower
    return _milp(need, free, club_counts, max_per_club)


def _milp(need: Mapping[str, int], free: Sequence[Candidate], club_counts: Counter, max_per_club: int) -> int | None:
    import numpy as np
    from scipy.optimize import Bounds, LinearConstraint, milp

    rows, lo, hi = [], [], []
    for pos, n in need.items():
        rows.append([1.0 if c.position == pos else 0.0 for c in free])
        lo.append(n)
        hi.append(n)
    for club in sorted({c.club for c in free}):
        rows.append([1.0 if c.club == club else 0.0 for c in free])
        lo.append(0)
        hi.append(max_per_club - club_counts[club])
    res = milp(np.array([c.price for c in free], dtype=float), constraints=LinearConstraint(np.array(rows), lo, hi),
               integrality=np.ones(len(free)), bounds=Bounds(0, 1))
    return int(round(res.fun)) if res.success else None


class SquadInputError(ValueError):
    """The draft sent by the client is not a squad the add action could have produced."""


def check_draft(squad: SquadIn, pool: Mapping[int, Candidate | Player], rules: SquadRules) -> None:
    ids = squad.player_ids()
    if len(set(ids)) != len(ids):
        raise SquadInputError("duplicate_player")
    for pos in POSITIONS:
        line = getattr(squad.starters, pos)
        if len(line) > rules.lines[pos][1]:
            raise SquadInputError("line_limit")
        bench = getattr(squad.bench, pos)
        for pid in [*line, *([bench] if bench is not None else [])]:
            if pid in pool and getattr(pool[pid], "position", None) != pos:
                raise SquadInputError("wrong_position")
    if len(squad.starter_ids()) > rules.starters:
        raise SquadInputError("too_many_starters")


def _slot_error(squad: SquadIn, slot: Slot, rules: SquadRules) -> str | None:
    """Whether the clicked slot can take a player of its position at all (independent of the player)."""
    if slot.kind == "bench":
        return "bench_slot_taken" if getattr(squad.bench, slot.position) is not None else None
    counts = {p: len(getattr(squad.starters, p)) for p in POSITIONS}
    if sum(counts.values()) >= rules.starters:
        return "starters_full"
    if counts[slot.position] >= rules.lines[slot.position][1]:
        return "line_full"
    counts[slot.position] += 1
    still = sum(max(0, rules.lines[p][0] - counts[p]) for p in POSITIONS)
    return None if still <= rules.starters - sum(counts.values()) else "lineup_not_completable"


def _completable(starters: Mapping[str, int], bench_empty: Sequence[str], taken: set[int], club_counts: Counter,
                 money: int, pool: Sequence[Candidate], rules: SquadRules) -> bool:
    for f in formations(rules):
        if any(starters[p] > f[p] for p in POSITIONS):
            continue
        need = Counter({p: f[p] - starters[p] for p in POSITIONS})
        need.update(bench_empty)
        cost = min_completion_cost(need, taken, club_counts, pool, rules.max_per_club)
        if cost is not None and cost <= money:
            return True
    return False


def legal_candidates(squad: SquadIn, slot: Slot, pool: Mapping[int, Candidate], rules: SquadRules,
                     known: Mapping[int, Candidate] | None = None) -> tuple[list[int], Counter]:
    """Candidates for `slot` that the add action would accept and that keep the squad completable.

    `pool`: addable players (candidates_from). `known`: every squad player's stored data (defaults to `pool`; a
    saved player Sport5 no longer offers still counts for budget and clubs). Returns (legal ids, exclusion reasons).
    """
    known = known if known is not None else pool
    reasons: Counter = Counter()
    if _slot_error(squad, slot, rules):
        reasons[_slot_error(squad, slot, rules)] += 1
        return [], reasons
    ids = squad.player_ids()
    taken = set(ids)
    cost = sum(known[i].price for i in ids if i in known)
    clubs = Counter(known[i].club for i in ids if i in known)
    starters = {p: len(getattr(squad.starters, p)) for p in POSITIONS}
    bench_empty = [p for p in POSITIONS if getattr(squad.bench, p) is None]
    if slot.kind == "starter":
        starters[slot.position] += 1
    else:
        bench_empty.remove(slot.position)
    completion_pool = list(pool.values())
    legal = []
    for c in sorted(pool.values(), key=lambda c: c.id):
        if c.position != slot.position:
            continue
        if c.id in taken:
            reasons["already_in_squad"] += 1
        elif c.price > rules.budget - cost:
            reasons["budget"] += 1
        elif clubs[c.club] >= rules.max_per_club:
            reasons["club_limit"] += 1
        elif not _completable(starters, bench_empty, taken | {c.id}, clubs + Counter({c.club: 1}),
                              rules.budget - cost - c.price, completion_pool, rules):
            reasons["completion_infeasible"] += 1
        else:
            legal.append(c.id)
    return legal, reasons


def rank(values: Mapping[int, float], legal: Iterable[int], k: int = MAX_RECOMMENDATIONS) -> list[int]:
    """Top-k legal players by expected points, highest first; ties by player id. Players without a value are left
    out (never ranked as zero)."""
    scored = [i for i in legal if values.get(i) is not None]
    return sorted(scored, key=lambda i: (-values[i], i))[:k]
