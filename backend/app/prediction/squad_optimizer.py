"""Exact legal Sport5 squad optimization from predicted ordinary fantasy points (no bonuses).

Rules (Sport5 Fantasy Champions League; club limits by stage as confirmed by the project owner, 2026-12-04):
- 15 players: 11 starters and 4 substitutes, exactly one substitute per position.
- Starting lines: GK exactly 1, DEF 3-5, MID 3-5, FWD 1-3.
- Total cost of all 15 players at most the stage budget; each player at most once.
- At most `CLUB_LIMITS[stage]` players from one club (the whole squad of 15).
- Only selectable players with a valid prediction are candidates: a missing prediction is never zero.

Objective (policy `xi_then_bench_v1`), solved exactly with SciPy's `milp` (HiGHS) in lexicographic stages:
1. maximize the sum of predicted ordinary points of the 11 starters (no captain multiplier, no chips);
2. with stage 1 held at its optimum, maximize the predicted points of the 4 substitutes (a fixed, common bench
   policy, not an estimate of how many points the bench will contribute);
3. with both held, prefer the lowest player ids (deterministic tie-break).
Captain and vice-captain are metadata only (the two highest-predicted starters); they never enter any score.

Optional starter exclusions (`not_starters`): players who may be in the squad but never in the starting XI. The
baseline passes none, which leaves the model above untouched. An experimental selection policy (for example
`availability_gate_v1` in `app.prediction.availability_gate`) passes its gated players; the objective, the
bench policy, the tie-break and every legality rule stay exactly as above, and `Squad.policy` names the policy.

Scoring a squad (`score_squad`): starters who played score their points; for each position, the first starter
who did not play is replaced by that position's substitute if the substitute played; unused substitutes score
nothing; no captain multiplier. A player who appeared and scored 0 counts 0; a player who did not appear is
substituted. Unknown participation or points makes the score incomplete (no total), never zero.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Iterable

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

POLICY_VERSION = "xi_then_bench_v1"
POSITIONS = ("GK", "DEF", "MID", "FWD")
STARTERS = 11
STARTER_LINES = {"GK": (1, 1), "DEF": (3, 5), "MID": (3, 5), "FWD": (1, 3)}
BENCH_PER_POSITION = 1
TOLERANCE = 1e-5  # stage-locking slack; values closer than this are treated as ties


class Stage(str, Enum):
    LEAGUE_PHASE = "league_phase"
    KNOCKOUT_PLAYOFF = "knockout_playoff"
    ROUND_OF_16 = "round_of_16"
    QUARTER_FINAL = "quarter_final"
    SEMI_FINAL = "semi_final"
    FINAL = "final"


# Maximum players per club by tournament stage (whole squad), as confirmed by the project owner.
CLUB_LIMITS: dict[Stage, int] = {
    Stage.LEAGUE_PHASE: 2,
    Stage.KNOCKOUT_PLAYOFF: 3,
    Stage.ROUND_OF_16: 4,
    Stage.QUARTER_FINAL: 7,
    Stage.SEMI_FINAL: 9,
    Stage.FINAL: 9,
}


class SquadRulesUnavailable(Exception):
    """The stage or budget of a round cannot be established; no squad is built."""


class SquadInfeasible(Exception):
    """No legal squad exists for these candidates and rules."""


@dataclass(frozen=True)
class SquadRules:
    stage: Stage
    budget: int
    max_per_club: int
    starters: int = STARTERS
    lines: tuple[tuple[str, int, int], ...] = tuple((p, *STARTER_LINES[p]) for p in POSITIONS)

    def line(self, position: str) -> tuple[int, int]:
        return next((lo, hi) for p, lo, hi in self.lines if p == position)

    def as_dict(self) -> dict:
        return {"stage": self.stage.value, "budget": self.budget, "max_per_club": self.max_per_club,
                "starters": self.starters, "lines": {p: [lo, hi] for p, lo, hi in self.lines},
                "bench": {p: BENCH_PER_POSITION for p in POSITIONS}}


def rules_for_stage(stage: Stage, budget: int | float | None) -> SquadRules:
    """The rules of a stage; the budget must come from the season/stage configuration (never guessed)."""
    if budget is None or budget <= 0:
        raise SquadRulesUnavailable(f"no configured budget for stage {stage.value}")
    return SquadRules(stage, int(budget), CLUB_LIMITS[stage])


def rules_for_round(season_id: int, round_id: int, season_budget: int | float | None,
                    league_phase_rounds: dict[int, frozenset[int]] | None = None) -> SquadRules:
    """Rules of a round whose stage is verified. Only league-phase rounds are verified today
    (app.services.transfers.VERIFIED_LEAGUE_PHASE_ROUNDS); their budget is the season's Sport5 starting budget.
    Any other round must be given an explicit stage and budget (`rules_for_stage`)."""
    if league_phase_rounds is None:
        from app.services.transfers import VERIFIED_LEAGUE_PHASE_ROUNDS
        league_phase_rounds = VERIFIED_LEAGUE_PHASE_ROUNDS
    if round_id in league_phase_rounds.get(season_id, frozenset()):
        return rules_for_stage(Stage.LEAGUE_PHASE, season_budget)
    raise SquadRulesUnavailable(f"round {round_id} of season {season_id} has no verified stage; pass the stage and budget explicitly")


def resolve_round_rules(season_id: int, round_id: int, season_budget: int | float | None,
                        stage: Stage | None = None, budget: int | float | None = None,
                        league_phase_rounds: dict[int, frozenset[int]] | None = None) -> SquadRules:
    """Rules for a round, from verified data or an explicit operator choice, never guessed:
    - no explicit stage: the round must be a verified league-phase round (season budget unless `budget` is given);
    - explicit stage: refused if it contradicts a verified league-phase round; a non-league stage needs an
      explicit budget, because stage budgets beyond the league phase are not in the stored rules."""
    if league_phase_rounds is None:
        from app.services.transfers import VERIFIED_LEAGUE_PHASE_ROUNDS
        league_phase_rounds = VERIFIED_LEAGUE_PHASE_ROUNDS
    verified_league = round_id in league_phase_rounds.get(season_id, frozenset())
    if stage is None:
        rules = rules_for_round(season_id, round_id, season_budget, league_phase_rounds)
        return rules if budget is None else rules_for_stage(rules.stage, budget)
    if verified_league and stage != Stage.LEAGUE_PHASE:
        raise SquadRulesUnavailable(f"round {round_id} is a verified league-phase round, not {stage.value}")
    if stage == Stage.LEAGUE_PHASE:
        return rules_for_stage(stage, budget if budget is not None else season_budget)
    if budget is None:
        raise SquadRulesUnavailable(f"stage {stage.value} needs an explicit budget (not in the stored season rules)")
    return rules_for_stage(stage, budget)


@dataclass(frozen=True)
class Candidate:
    player_id: int
    position: str
    price: int
    club_id: int
    predicted: float


@dataclass
class Squad:
    starters: dict[str, list[int]]  # position -> player ids, highest predicted first
    bench: dict[str, int]
    captain_id: int
    vice_captain_id: int
    formation: str
    cost: int
    budget: int
    club_counts: dict[int, int]
    predicted_starting_xi: float
    predicted_bench: float
    rules: SquadRules
    policy: str = POLICY_VERSION
    solver: dict = field(default_factory=dict)

    def player_ids(self) -> list[int]:
        return [pid for p in POSITIONS for pid in self.starters[p]] + [self.bench[p] for p in POSITIONS]

    def as_dict(self) -> dict:
        return {"starters": self.starters, "bench": self.bench, "captain_id": self.captain_id,
                "vice_captain_id": self.vice_captain_id, "formation": self.formation, "cost": self.cost,
                "budget": self.budget, "remaining_budget": self.budget - self.cost,
                "club_counts": {str(k): v for k, v in sorted(self.club_counts.items())},
                "predicted_starting_xi": self.predicted_starting_xi, "predicted_bench": self.predicted_bench,
                "predicted_bonus_free_squad_points": self.predicted_starting_xi,
                "expected_substitute_contribution": None,
                "rules": self.rules.as_dict(), "policy": self.policy, "solver": self.solver}


def validate_candidates(candidates: Iterable[Candidate]) -> list[Candidate]:
    out, seen = [], set()
    for c in candidates:
        if c.player_id in seen:
            raise ValueError(f"duplicate candidate {c.player_id}")
        seen.add(c.player_id)
        if c.position not in POSITIONS:
            raise ValueError(f"candidate {c.player_id} has no valid position")
        if c.price is None or c.price <= 0 or c.club_id is None:
            raise ValueError(f"candidate {c.player_id} lacks a price or club")
        if c.predicted is None or not math.isfinite(c.predicted):
            raise ValueError(f"candidate {c.player_id} has no valid prediction")
        out.append(c)
    return sorted(out, key=lambda c: c.player_id)


def legal_formations(rules: SquadRules) -> list[tuple[int, int, int]]:
    """Every (DEF, MID, FWD) starting line allowed by the rules (seven under Sport5's lines)."""
    gk = rules.line("GK")[0]
    ranges = [range(rules.line(p)[0], rules.line(p)[1] + 1) for p in POSITIONS[1:]]
    return [f for f in ((d, m, w) for d in ranges[0] for m in ranges[1] for w in ranges[2]) if gk + sum(f) == rules.starters]


def formation_name(formation: tuple[int, int, int]) -> str:
    return "-".join(str(v) for v in formation)


def _model(cands: list[Candidate], rules: SquadRules, formation: tuple[int, int, int] | None = None):
    """Variables: x[0:n] = starter, x[n:2n] = substitute (binary). Returns (A, lower, upper).
    The starting lines are ranges (any legal formation); `formation` pins DEF/MID/FWD for validation only."""
    n = len(cands)
    fixed = {} if formation is None else dict(zip(POSITIONS[1:], formation))
    rows, lo, hi = [], [], []

    def add(coeffs: dict[int, float], low: float, high: float):
        row = np.zeros(2 * n)
        for j, v in coeffs.items():
            row[j] = v
        rows.append(row)
        lo.append(low)
        hi.append(high)

    for i in range(n):  # each player at most once
        add({i: 1, n + i: 1}, 0, 1)
    add({i: 1 for i in range(n)}, rules.starters, rules.starters)
    for p in POSITIONS:
        idx = [i for i, c in enumerate(cands) if c.position == p]
        low, high = (fixed[p], fixed[p]) if p in fixed else rules.line(p)
        add({i: 1 for i in idx}, low, high)
        add({n + i: 1 for i in idx}, BENCH_PER_POSITION, BENCH_PER_POSITION)
    cost = {i: c.price for i, c in enumerate(cands)}
    cost.update({n + i: c.price for i, c in enumerate(cands)})
    add(cost, 0, rules.budget)
    for club in sorted({c.club_id for c in cands}):
        idx = [i for i, c in enumerate(cands) if c.club_id == club]
        add({**{i: 1 for i in idx}, **{n + i: 1 for i in idx}}, 0, rules.max_per_club)
    return np.array(rows), np.array(lo, dtype=float), np.array(hi, dtype=float)


def _solve(c_vec, A, lo, hi, n2, upper=None):
    res = milp(c=c_vec, constraints=LinearConstraint(A, lo, hi), integrality=np.ones(n2),
               bounds=Bounds(np.zeros(n2), np.ones(n2) if upper is None else upper), options={"disp": False, "mip_rel_gap": 0})
    return res


def optimize_squad(candidates: Iterable[Candidate], rules: SquadRules, formation: tuple[int, int, int] | None = None,
                   not_starters: Iterable[int] = (), policy: str = POLICY_VERSION) -> Squad:
    """The exact optimum of the lexicographic objective described in the module docstring. The formation is
    free (chosen by the objective) unless `formation` = (DEF, MID, FWD) pins it, which is used to validate that
    the free optimum equals the best of the separately optimized legal formations. Players in `not_starters` may
    be substitutes but never starters (their starter variable is fixed to 0); with none, this is the baseline."""
    cands = validate_candidates(candidates)
    n = len(cands)
    if n == 0:
        raise SquadInfeasible("no candidates")
    if formation is not None and tuple(formation) not in legal_formations(rules):
        raise ValueError(f"illegal formation {formation}")
    blocked = frozenset(not_starters)
    if blocked and policy == POLICY_VERSION:
        raise ValueError("starter exclusions need a named experimental policy")
    upper = None
    if blocked:
        upper = np.ones(2 * n)
        for i, c in enumerate(cands):
            if c.player_id in blocked:
                upper[i] = 0.0
    A, lo, hi = _model(cands, rules, formation)
    pred = np.array([c.predicted for c in cands])
    zeros = np.zeros(n)
    stages = []

    # Stage 1: starting XI predicted points (milp minimizes).
    res = _solve(np.concatenate([-pred, zeros]), A, lo, hi, 2 * n, upper)
    if res.status != 0 or res.x is None:
        raise SquadInfeasible(f"no legal squad: {res.message}" + (f" ({len(blocked)} players barred from the starting XI)" if blocked else ""))
    xi_opt = float(pred @ np.round(res.x[:n]))  # exact value of the integer solution, not the solver-reported objective
    stages.append({"objective": "max predicted starting XI", "value": xi_opt, "status": res.status, "message": res.message})

    # Stage 2: bench predicted points with the XI optimum held.
    A2 = np.vstack([A, np.concatenate([pred, zeros])])
    lo2, hi2 = np.append(lo, xi_opt - TOLERANCE * max(1.0, abs(xi_opt))), np.append(hi, np.inf)
    res = _solve(np.concatenate([zeros, -pred]), A2, lo2, hi2, 2 * n, upper)
    if res.status != 0 or res.x is None:
        raise SquadInfeasible(f"bench stage failed: {res.message}")
    bench_opt = float(pred @ np.round(res.x[n:]))
    stages.append({"objective": "max predicted substitutes (fixed bench policy)", "value": bench_opt, "status": res.status})

    # Stage 3: deterministic tie-break, lowest player ids (rank weights), both optima held.
    A3 = np.vstack([A2, np.concatenate([zeros, pred])])
    lo3, hi3 = np.append(lo2, bench_opt - TOLERANCE * max(1.0, abs(bench_opt))), np.append(hi2, np.inf)
    ranks = np.arange(1, n + 1, dtype=float)
    res = _solve(np.concatenate([ranks, ranks]), A3, lo3, hi3, 2 * n, upper)
    if res.status != 0 or res.x is None:
        raise SquadInfeasible(f"tie-break stage failed: {res.message}")
    stages.append({"objective": "deterministic tie-break (lowest player ids)", "status": res.status})

    x = np.round(res.x).astype(int)
    starters = [cands[i] for i in range(n) if x[i] == 1]
    bench = [cands[i] for i in range(n) if x[n + i] == 1]
    order = lambda c: (-c.predicted, c.player_id)  # noqa: E731
    starters_by_pos = {p: [c.player_id for c in sorted((c for c in starters if c.position == p), key=order)] for p in POSITIONS}
    bench_by_pos = {c.position: c.player_id for c in bench}
    ranked = sorted(starters, key=order)
    clubs: dict[int, int] = {}
    for c in starters + bench:
        clubs[c.club_id] = clubs.get(c.club_id, 0) + 1
    squad = Squad(
        starters=starters_by_pos, bench=bench_by_pos, captain_id=ranked[0].player_id, vice_captain_id=ranked[1].player_id,
        formation="-".join(str(len(starters_by_pos[p])) for p in POSITIONS[1:]),
        cost=sum(c.price for c in starters + bench), budget=rules.budget, club_counts=clubs,
        predicted_starting_xi=round(sum(c.predicted for c in starters), 6), predicted_bench=round(sum(c.predicted for c in bench), 6),
        rules=rules, policy=policy, solver={"method": "scipy.optimize.milp (HiGHS), lexicographic, mip_rel_gap=0", "stages": stages,
                             "candidates": n, "optimal": True,
                             "formation_constraint": "free" if formation is None else formation_name(tuple(formation)),
                             "starter_exclusions": len(blocked)},
    )
    problems = check_squad(squad, {c.player_id: c for c in cands}, blocked)
    if problems:
        raise SquadInfeasible(f"solver returned an illegal squad: {problems}")
    return squad


def check_squad(squad: Squad, candidates: dict[int, Candidate], not_starters: Iterable[int] = ()) -> list[str]:
    """Independent legality check of a squad against its rules and candidate attributes (and, for an
    experimental policy, its starter exclusions)."""
    rules, problems = squad.rules, []
    ids = squad.player_ids()
    if len(ids) != 15 or len(set(ids)) != 15:
        problems.append("squad must have 15 distinct players")
    if any(pid not in candidates for pid in ids):
        problems.append("player outside the candidate pool")
        return problems
    if sum(len(v) for v in squad.starters.values()) != rules.starters:
        problems.append("starting XI must have 11 players")
    for p in POSITIONS:
        low, high = rules.line(p)
        if not low <= len(squad.starters[p]) <= high:
            problems.append(f"{p} starters outside {low}-{high}")
        if any(candidates[pid].position != p for pid in squad.starters[p]):
            problems.append(f"wrong position in {p} line")
        if p not in squad.bench or candidates[squad.bench[p]].position != p:
            problems.append(f"bench needs one {p}")
    if sum(candidates[pid].price for pid in ids) > rules.budget:
        problems.append("over budget")
    clubs: dict[int, int] = {}
    for pid in ids:
        clubs[candidates[pid].club_id] = clubs.get(candidates[pid].club_id, 0) + 1
    if any(v > rules.max_per_club for v in clubs.values()):
        problems.append("club limit exceeded")
    starters = {pid for v in squad.starters.values() for pid in v}
    if squad.captain_id not in starters or squad.vice_captain_id not in starters or squad.captain_id == squad.vice_captain_id:
        problems.append("captain/vice must be two different starters")
    if starters & set(not_starters):
        problems.append("a player barred from the starting XI was selected as a starter")
    return problems


def formation_scan(candidates: Iterable[Candidate], rules: SquadRules, not_starters: Iterable[int] = (),
                   policy: str = POLICY_VERSION) -> dict:
    """Validation: the free optimum next to a separately optimized squad for every legal formation.

    `consistent` holds when the free XI optimum equals the best fixed-formation XI optimum within the
    stage-locking tolerance and the free formation is one of the formations attaining it. Formations within the
    tolerance of the best are reported as `tied`; the bench policy, then the lowest player ids, chose among them.
    """
    cands = validate_candidates(candidates)
    free = optimize_squad(cands, rules, not_starters=not_starters, policy=policy)
    rows = {}
    for f in legal_formations(rules):
        name = formation_name(f)
        try:
            sq = optimize_squad(cands, rules, f, not_starters=not_starters, policy=policy)
            rows[name] = {"feasible": True, "squad": sq, "predicted_starting_xi": sq.predicted_starting_xi,
                          "predicted_bench": sq.predicted_bench, "cost": sq.cost,
                          "status": "optimal" if all(st["status"] == 0 for st in sq.solver["stages"]) else "not optimal"}
        except SquadInfeasible as exc:
            rows[name] = {"feasible": False, "squad": None, "predicted_starting_xi": None, "predicted_bench": None,
                          "cost": None, "status": f"infeasible: {exc}"}
    feasible = {k: v for k, v in rows.items() if v["feasible"]}
    best = max((v["predicted_starting_xi"] for v in feasible.values()), default=None)
    tol = TOLERANCE * max(1.0, abs(best)) if best is not None else 0.0
    for v in rows.values():
        v["difference_from_best"] = None if not v["feasible"] else v["predicted_starting_xi"] - best
    tied = sorted(k for k, v in feasible.items() if best - v["predicted_starting_xi"] <= tol)
    consistent = best is not None and abs(free.predicted_starting_xi - best) <= tol and free.formation in tied
    if len(tied) == 1:
        verdict = "strict optimum"
    else:
        verdict = "tied on predicted XI; chosen by the bench policy then the lowest player ids"
    return {"free": free, "formations": rows, "best_predicted_starting_xi": best, "tolerance": tol,
            "tied_formations": tied, "consistent": consistent, "verdict": verdict,
            "runner_up_gap": (best - max((v["predicted_starting_xi"] for k, v in feasible.items() if k not in tied), default=best))
                             if best is not None else None}


@dataclass(frozen=True)
class Outcome:
    played: bool | None  # None: participation unknown
    points: int | None  # ordinary Sport5 points; None: unknown


def score_squad(squad: Squad, outcomes: dict[int, Outcome]) -> dict:
    """Bonus-free actual score with Sport5's automatic same-position substitutions (no captain multiplier)."""
    missing, lines, subs = [], [], []

    def need(pid: int, why: str) -> Outcome | None:
        o = outcomes.get(pid)
        if o is None or o.played is None:
            missing.append({"player_id": pid, "reason": "participation_unknown", "needed_for": why})
            return None
        if o.played and o.points is None:
            missing.append({"player_id": pid, "reason": "points_unknown", "needed_for": why})
            return None
        return o

    starting_points, substitute_points = 0, 0
    for p in POSITIONS:
        first_absent = None
        for pid in squad.starters[p]:
            o = need(pid, "starter")
            played = o.played if o else None
            if o and o.played:
                starting_points += o.points
            elif o and first_absent is None:
                first_absent = pid
            lines.append({"player_id": pid, "position": p, "role": "starter", "played": played,
                          "points": o.points if o else None, "counted": bool(o and o.played)})
        sub = squad.bench[p]
        so = need(sub, f"substitute ({p})") if first_absent is not None else outcomes.get(sub)
        activated = first_absent is not None and so is not None and so.played is True
        if activated:
            substitute_points += so.points
            subs.append({"position": p, "out": first_absent, "in": sub})
        lines.append({"player_id": sub, "position": p, "role": "substitute", "played": so.played if so else None,
                      "points": so.points if so else None, "counted": activated})
    complete = not missing
    return {"status": "complete" if complete else "incomplete", "missing": missing,
            "actual_starting_xi": starting_points if complete else None,
            "actual_substitute_contribution": substitute_points if complete else None,
            "actual_bonus_free_squad_points": starting_points + substitute_points if complete else None,
            "substitutions": subs, "players": lines,
            "captain_multiplier_applied": False, "chips_applied": False}


def expected_substitute_contribution(squad: Squad, appearance: dict[int, tuple[float, float]]) -> float | None:
    """Diagnostic only: expected autosub points if appearances are independent, from a model's appearance
    probability and points given appearance (pid -> (p, points)). None when any needed value is missing, so a
    model without appearance probabilities gets no estimate (never a made-up bench multiplier)."""
    total = 0.0
    for p in POSITIONS:
        needed = squad.starters[p] + [squad.bench[p]]
        if any(pid not in appearance or any(v is None or not math.isfinite(v) for v in appearance[pid]) for pid in needed):
            return None
        all_start = math.prod(appearance[pid][0] for pid in squad.starters[p])
        sub_p, sub_points = appearance[squad.bench[p]]
        total += (1 - all_start) * sub_p * sub_points
    return total


def hindsight_optimum(candidates: Iterable[Candidate], outcomes: dict[int, Outcome], rules: SquadRules) -> tuple[Squad, dict]:
    """The best legal bonus-free squad with the actual results (same rules and candidates).

    Upper bound: after automatic substitutions a squad's score is the points of 11 players of one legal
    formation drawn from its 15 (a non-appearing player adds 0), so no squad scores more than the best legal
    starting XI with actual points (non-appearance = 0), which the optimizer solves exactly. The returned squad is
    scored with the real autosub rule; when that reaches the bound it is the exact optimum (`exact`). Otherwise
    (an activated substitute with negative points, or candidates with unknown outcomes, which are excluded)
    `exact` is False and no regret should be reported.
    """
    usable, excluded = [], []
    for c in candidates:
        o = outcomes.get(c.player_id)
        if o is None or o.played is None or (o.played and o.points is None):
            excluded.append(c.player_id)
            continue
        usable.append(Candidate(c.player_id, c.position, c.price, c.club_id, float(o.points if o.played else 0)))
    squad = optimize_squad(usable, rules)
    score = score_squad(squad, outcomes)
    bound = squad.predicted_starting_xi
    realized = score["actual_bonus_free_squad_points"]
    exact = not excluded and realized is not None and abs(realized - bound) < 1e-6
    return squad, {"excluded_unknown_outcomes": sorted(excluded), "upper_bound": bound, "score": score, "exact": exact}
