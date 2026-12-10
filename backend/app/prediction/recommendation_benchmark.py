"""Position-specific player-recommendation benchmark (docs/player-recommendation-benchmark.md). Research only.

Imported by nothing in the application. Command (from backend/), after recommendation_tables.py:

    python -m app.prediction.recommendation_benchmark WALK_FORWARD_DIR TABLES_JSON OUT_DIR
    python -m app.prediction.recommendation_benchmark --concentration WALK_FORWARD_DIR TABLES_JSON OUT_DIR

The task evaluated is the application's add-player action: a user with a (partial or complete) squad opens the
player list for one slot (a position, starter or bench) and is shown the five legal players with the highest
predicted points. Every rule below is fixed before any outcome is read:

* squad contexts and scenarios are generated from pre-deadline information only (prices, clubs, positions, the
  original models' pre-deadline predictions, pre-cutoff features) with fixed seeds, identically for all methods;
* candidate legality is the application's add check (position, not already in the squad, price <= remaining
  budget, club count < limit) plus exact feasibility of completing the open slots afterwards; in a replacement the
  outgoing player is removed from the squad before the checks and is not himself a candidate;
* outcomes (actual round points) are joined only in `evaluate`, after every ranked list exists.
"""
from __future__ import annotations

import json
import math
import os
import random
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from statistics import mean, pstdev
from typing import Iterable, Mapping, Sequence

from .metrics import spearman
from .squad_optimizer import POSITIONS, Candidate, Outcome, Stage, Squad, check_squad, optimize_squad, rules_for_stage, score_squad

BUDGET = 120_000_000
MAX_PER_CLUB = 2
TOP_K = 5
HIGH_SCORE = 10  # absolute high-score threshold (points in the round), as in the earlier squad studies
POS = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}
VALID = ("official", "reconstructed_validated_rules", "no_appearance")
ROUNDS = (285, 286, 287, 288, 289, 290)
MD = {r: i + 1 for i, r in enumerate(ROUNDS)}
ADVANCED = ("gb_v4", "gb_v4_two_stage", "event_v3", "gb_v4+L", "gb_v4_two_stage+L", "gb_v4_two_stage+L+F",
            "event_v4_research")
ORIGINAL_SQUAD_MODELS = ("gb_v4", "gb_v4_two_stage", "event_v3")
FORMATIONS = ((3, 4, 3), (3, 5, 2), (4, 3, 3), (4, 4, 2), (4, 5, 1), (5, 3, 2), (5, 4, 1))
SEED = 20261210
N_SAMPLED_SQUADS = 10
N_PARTIAL_PER_SQUAD = 5
N_NEAR_COMPLETE_PER_SQUAD = 5


# --------------------------------------------------------------------------------------------- players

@dataclass(frozen=True)
class Player:
    id: int
    position: str
    price: int
    club: int


@dataclass(frozen=True)
class Slot:
    position: str
    kind: str  # "starter" | "bench"


@dataclass(frozen=True)
class Scenario:
    """One add-player action. `squad` is the squad after removing `outgoing` (if any); `open_slots` are all empty
    slots of that squad, `target` the clicked one (included in open_slots)."""
    id: str
    round_id: int
    type: str  # empty_slot | replacement | near_complete
    source: str  # squad context source
    squad: tuple[int, ...]
    open_slots: tuple[Slot, ...]
    target: Slot
    outgoing: int | None


# ------------------------------------------------------------------------------------- legality checks

def club_counts(squad: Iterable[int], players: Mapping[int, Player]) -> Counter:
    return Counter(players[i].club for i in squad)


def remaining_budget(squad: Iterable[int], players: Mapping[int, Player], budget: int = BUDGET) -> int:
    return budget - sum(players[i].price for i in squad)


def immediate_error(squad: Sequence[int], candidate: Player, target: Slot, players: Mapping[int, Player],
                    budget: int = BUDGET, max_per_club: int = MAX_PER_CLUB) -> str | None:
    """The application's add check (frontend lib/squad.ts additionError + slot position)."""
    if candidate.id in squad:
        return "already_in_squad"
    if candidate.position != target.position:
        return "wrong_position"
    if candidate.price > remaining_budget(squad, players, budget):
        return "budget"
    if club_counts(squad, players)[candidate.club] >= max_per_club:
        return "club_limit"
    return None


def min_completion_cost(squad: Sequence[int], slots: Sequence[Slot], pool: Sequence[Player],
                        players: Mapping[int, Player], max_per_club: int = MAX_PER_CLUB) -> int | None:
    """Exact minimum total price of filling `slots` (positions) from `pool`, respecting club limits given the
    squad's current club counts. None when no legal completion exists. Exact: a greedy lower bound and a greedy
    feasible upper bound decide most cases; otherwise a small integer program decides."""
    if not slots:
        return 0
    need = Counter(s.position for s in slots)
    taken = set(squad)
    counts = club_counts(squad, players)
    free = [p for p in pool if p.id not in taken and counts[p.club] < max_per_club]
    by_pos = {pos: sorted((p for p in free if p.position == pos), key=lambda p: (p.price, p.id)) for pos in need}
    if any(len(by_pos[pos]) < n for pos, n in need.items()):
        return None
    lower = sum(p.price for pos, n in need.items() for p in by_pos[pos][:n])
    # Greedy with club caps (cheapest first across positions) gives a feasible solution, i.e. an upper bound.
    left, used, upper = dict(need), Counter(), 0
    for p in sorted((p for pos in need for p in by_pos[pos]), key=lambda p: (p.price, p.id)):
        if left[p.position] and counts[p.club] + used[p.club] < max_per_club:
            left[p.position] -= 1
            used[p.club] += 1
            upper += p.price
    if not any(left.values()) and upper == lower:
        return lower
    return _milp_completion(need, free, counts, max_per_club)


def _milp_completion(need: Counter, free: Sequence[Player], counts: Counter, max_per_club: int) -> int | None:
    import numpy as np
    from scipy.optimize import Bounds, LinearConstraint, milp
    cand = [p for p in free if p.position in need]
    if not cand:
        return None
    c = np.array([p.price for p in cand], dtype=float)
    rows, lo, hi = [], [], []
    for pos, n in need.items():
        rows.append([1.0 if p.position == pos else 0.0 for p in cand])
        lo.append(n)
        hi.append(n)
    for club in sorted({p.club for p in cand}):
        rows.append([1.0 if p.club == club else 0.0 for p in cand])
        lo.append(0)
        hi.append(max_per_club - counts[club])
    res = milp(c, constraints=LinearConstraint(np.array(rows), lo, hi), integrality=np.ones(len(cand)),
               bounds=Bounds(0, 1))
    if not res.success:
        return None
    return int(round(res.fun))


def legal_candidates(sc: Scenario, pool: Sequence[Player], players: Mapping[int, Player],
                     budget: int = BUDGET) -> tuple[list[int], Counter]:
    """Candidates that are immediately legal for the target slot and keep the squad completable.
    Returns (legal ids, exclusion reasons among the target position's pool)."""
    legal, reasons = [], Counter()
    rest = list(sc.open_slots)
    rest.remove(sc.target)
    for p in pool:
        if p.position != sc.target.position:
            continue
        if p.id == sc.outgoing:  # the user removed this player to replace him
            reasons["outgoing_player"] += 1
            continue
        err = immediate_error(sc.squad, p, sc.target, players, budget)
        if err is None and rest:
            after = (*sc.squad, p.id)
            cost = min_completion_cost(after, rest, pool, players)
            if cost is None or cost > remaining_budget(after, players, budget):
                err = "completion_infeasible"
        if err:
            reasons[err] += 1
        else:
            legal.append(p.id)
    return legal, reasons


def recommend(values: Mapping[int, float], legal: Iterable[int], k: int = TOP_K) -> list[int]:
    """Top-k legal players by predicted value; ties broken by player id (deterministic)."""
    scored = [i for i in legal if values.get(i) is not None]
    return sorted(scored, key=lambda i: (-values[i], i))[:k]


def validate_recommendation(sc: Scenario, pid: int, pool: Sequence[Player], players: Mapping[int, Player],
                            budget: int = BUDGET) -> bool:
    """Independent re-check after selection: the squad with `pid` added is legal and still completable."""
    after = (*sc.squad, pid)
    if pid == sc.outgoing or len(set(after)) != len(after) or players[pid].position != sc.target.position:
        return False
    if remaining_budget(after, players, budget) < 0 or max(club_counts(after, players).values()) > MAX_PER_CLUB:
        return False
    rest = list(sc.open_slots)
    rest.remove(sc.target)
    cost = min_completion_cost(after, rest, pool, players)
    return cost is not None and cost <= remaining_budget(after, players, budget)


# ------------------------------------------------------------------------------------ squad contexts

def squad_slots(squad: Squad) -> dict[int, Slot]:
    out = {pid: Slot(p, "starter") for p in POSITIONS for pid in squad.starters[p]}
    out.update({squad.bench[p]: Slot(p, "bench") for p in POSITIONS})
    return out


def optimized_squad(values: Mapping[int, float], ids: Iterable[int], players: Mapping[int, Player]) -> dict[int, Slot]:
    cands = {i: Candidate(i, players[i].position, players[i].price, players[i].club, float(values[i]))
             for i in sorted(ids) if values.get(i) is not None}
    squad = optimize_squad(cands.values(), rules_for_stage(Stage.LEAGUE_PHASE, BUDGET))
    if check_squad(squad, cands):
        raise ValueError("illegal optimized squad")
    return squad_slots(squad)


def sampled_squad(rng: random.Random, pool: Sequence[Player], players: Mapping[int, Player]) -> dict[int, Slot]:
    """A uniformly-random legal squad: random formation, slots filled in random order, each by a uniformly random
    player among those that keep the rest of the squad completable within budget and club limits."""
    d, m, f = rng.choice(FORMATIONS)
    slots = ([Slot("GK", "starter")] + [Slot("DEF", "starter")] * d + [Slot("MID", "starter")] * m
             + [Slot("FWD", "starter")] * f + [Slot(p, "bench") for p in POSITIONS])
    order = list(range(len(slots)))
    rng.shuffle(order)
    chosen: dict[int, Slot] = {}
    for n, idx in enumerate(order):
        slot = slots[idx]
        rest = [slots[j] for j in order[n + 1:]]
        sq = tuple(chosen)
        options = []
        for p in pool:
            if p.position != slot.position or immediate_error(sq, p, slot, players) is not None:
                continue
            after = (*sq, p.id)
            cost = min_completion_cost(after, rest, pool, players) if rest else 0
            if cost is not None and cost <= remaining_budget(after, players):
                options.append(p.id)
        if not options:
            raise ValueError("sampling reached an infeasible state")
        chosen[rng.choice(sorted(options))] = slot
    return chosen


def build_contexts(rid: int, pool: Sequence[Player], players: Mapping[int, Player], original_values: Mapping[str, Mapping[int, float]],
                   heuristic_values: Mapping[str, Mapping[int, float]]) -> list[tuple[str, dict[int, Slot]]]:
    ids = [p.id for p in pool]
    contexts = [(f"original_model:{m}", optimized_squad(original_values[m], ids, players)) for m in ORIGINAL_SQUAD_MODELS]
    contexts += [(f"heuristic:{h}", optimized_squad(v, ids, players)) for h, v in heuristic_values.items()]
    rng = random.Random(SEED * 1000 + rid)
    contexts += [(f"sampled:{n}", sampled_squad(rng, pool, players)) for n in range(N_SAMPLED_SQUADS)]
    return contexts


def build_scenarios(rid: int, contexts: Sequence[tuple[str, dict[int, Slot]]]) -> list[Scenario]:
    """Replacement: every squad player is the outgoing player once. Empty slot: N partial squads per context
    with 3-8 random players removed, one removed slot clicked. Near complete: N pairs removed, one clicked."""
    rng = random.Random(SEED * 7 + rid)
    out = []
    for source, squad in contexts:
        members = sorted(squad)
        for pid in members:
            rest = tuple(i for i in members if i != pid)
            out.append(Scenario(f"{rid}:{source}:R{pid}", rid, "replacement", source, rest, (squad[pid],), squad[pid], pid))
        for n in range(N_PARTIAL_PER_SQUAD):
            removed = rng.sample(members, rng.randint(3, 8))
            target = squad[rng.choice(removed)]
            rest = tuple(i for i in members if i not in removed)
            out.append(Scenario(f"{rid}:{source}:E{n}", rid, "empty_slot", source, rest,
                                tuple(squad[i] for i in removed), target, None))
        for n in range(N_NEAR_COMPLETE_PER_SQUAD):
            removed = rng.sample(members, 2)
            target = squad[removed[0]]
            rest = tuple(i for i in members if i not in removed)
            out.append(Scenario(f"{rid}:{source}:C{n}", rid, "near_complete", source, rest,
                                tuple(squad[i] for i in removed), target, None))
    return out


# --------------------------------------------------------------------------------------------- metrics

def ndcg(ranked_gains: Sequence[float], all_gains: Sequence[float], k: int) -> float | None:
    ideal = sorted(all_gains, reverse=True)[:k]
    idcg = sum(g / math.log2(i + 2) for i, g in enumerate(ideal))
    if idcg <= 0:
        return None
    return sum(g / math.log2(i + 2) for i, g in enumerate(ranked_gains[:k])) / idcg


def pairwise_accuracy(pred: Sequence[float], actual: Sequence[float]) -> float | None:
    """Share of pairs with different actual points ordered correctly; a predicted tie counts one half."""
    import numpy as np
    p, a = np.asarray(pred, dtype=float), np.asarray(actual, dtype=float)
    iu = np.triu_indices(len(p), 1)
    dp, da = (p[:, None] - p[None, :])[iu], (a[:, None] - a[None, :])[iu]
    mask = da != 0
    total = int(mask.sum())
    if not total:
        return None
    good = float(((dp * da)[mask] > 0).sum()) + 0.5 * float((dp[mask] == 0).sum())
    return good / total


def scenario_metrics(ranked: Sequence[int], legal: Sequence[int], values: Mapping[int, float],
                     points: Mapping[int, float], outgoing_points: float | None) -> dict:
    pts = [points[i] for i in legal]
    best = max(pts)
    floor = min(pts)
    gains = {i: points[i] - floor for i in legal}
    high = [i for i in legal if points[i] >= HIGH_SCORE]
    top = [points[i] for i in ranked]
    scored = [i for i in legal if values.get(i) is not None]
    out = {
        "n_legal": len(legal), "n_ranked": len(ranked),
        "top1": top[0], "top3_mean": mean(top[:3]), "top5_mean": mean(top[:5]),
        "top3_best": max(top[:3]), "top5_best": max(top[:5]),
        "regret": best - top[0], "oracle_best": best,
        "high_scorers_eligible": len(high),
        "high_scorer_recall5": (sum(i in ranked for i in high) / len(high)) if high else None,
        "high_scorer_hit5": (any(i in ranked for i in high)) if high else None,
        "ndcg3": ndcg([gains[i] for i in ranked], list(gains.values()), 3),
        "ndcg5": ndcg([gains[i] for i in ranked], list(gains.values()), 5),
        "spearman": spearman([values[i] for i in scored], [points[i] for i in scored]),
        "pairwise": pairwise_accuracy([values[i] for i in scored], [points[i] for i in scored]),
    }
    if outgoing_points is not None:
        out["replacement_gain"] = top[0] - outgoing_points
    return out


# ------------------------------------------------------------------------------------------ baselines

def _num(row, key):
    v = (row or {}).get(key)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


BASELINE_DEFINITIONS = {
    "baseline:recent_points": "form_last3_points_avg (season-12 exact points, last 3 team matches; 0 if none)",
    "baseline:season_points_per_match": "points_known_sum / team_matches_played_before (season 12 exact; non-appearance = 0)",
    "baseline:playing_time": "season minutes / (90 * team matches played before the cutoff)",
    "baseline:price": "Sport5 price",
    "baseline:form_x_reliability": "form_last3_points_avg * appearance_rate (fixed product, no fitted weight)",
}
# Not used: previous-season point averages (outcome-censored, docs/shared-feature-quality-audit.md) and
# provisional averages. Every baseline except price needs season-12 history, so it is omitted for MD1.
NEEDS_CURRENT_SEASON = ("baseline:recent_points", "baseline:season_points_per_match", "baseline:playing_time",
                        "baseline:form_x_reliability")


def baseline_values(features: Mapping[int, dict], players: Mapping[int, Player], ids: Iterable[int]) -> dict[str, dict[int, float]]:
    out = {name: {} for name in BASELINE_DEFINITIONS}
    for i in ids:
        row = features.get(i) or {}
        matches = _num(row, "team_matches_played_before") or 0
        form = _num(row, "form_last3_points_avg") or 0.0
        out["baseline:price"][i] = float(players[i].price)
        if matches > 0:
            out["baseline:recent_points"][i] = form
            out["baseline:season_points_per_match"][i] = (_num(row, "points_known_sum") or 0.0) / matches
            out["baseline:playing_time"][i] = (_num(row, "minutes") or 0.0) / (90 * matches)
            out["baseline:form_x_reliability"][i] = form * (_num(row, "appearance_rate") or 0.0)
    return {k: v for k, v in out.items() if v}


# ------------------------------------------------------------------------------------------- the run

def round_inputs(rnd: dict, reference: Mapping[int, dict], results: Mapping[int, dict]):
    preds = {m: {int(k): v for k, v in p.items()} for m, p in rnd["predictions"].items()}
    features = {int(k): v for k, v in rnd["features"].items()}
    players = {i: Player(i, POS[r["position_code"]], int(r["price"]), r["team_id"]) for i, r in reference.items()
               if r.get("position_code") in POS and r.get("price") is not None}
    common = set(players) & set(results)
    for m in ADVANCED:
        common &= set(preds[m])
    pool = [players[i] for i in sorted(common)]
    return preds, features, players, pool


def evaluate(scenarios, lists, legal_sets, values_by_method, results, players, pool) -> list[dict]:
    """Joins outcomes to already-built ranked lists. `lists[method][scenario.id]` -> ranked ids."""
    points = {i: float(results[i]["target_points"]) for i in results}
    rows = []
    for sc in scenarios:
        legal = legal_sets[sc.id]
        if not legal:
            continue
        out_pts = points.get(sc.outgoing) if sc.outgoing is not None else None
        for method, by_scenario in lists.items():
            ranked = by_scenario[sc.id]
            if not ranked:
                continue
            m = scenario_metrics(ranked, legal, values_by_method[method], points, out_pts)
            m.update(method=method, scenario=sc.id, round_id=sc.round_id, type=sc.type, source=sc.source.split(":")[0],
                     position=sc.target.position, slot=sc.target.kind,
                     legal_rate=mean(validate_recommendation(sc, i, pool, players) for i in ranked))
            rows.append(m)
    return rows


METRICS = ("top1", "top3_mean", "top5_mean", "top3_best", "top5_best", "regret", "high_scorer_recall5",
           "high_scorer_hit5", "ndcg3", "ndcg5", "spearman", "pairwise", "replacement_gain", "legal_rate")


def summarize(rows: Sequence[dict], key=lambda r: ()) -> dict:
    """Mean of each metric per group, computed as the mean of per-round means (rounds weighted equally), with the
    per-round means and their spread; scenario rows within a round are correlated and not treated as independent."""
    groups = defaultdict(lambda: defaultdict(list))
    for r in rows:
        groups[(r["method"], *key(r))][r["round_id"]].append(r)
    out = {}
    for g, by_round in groups.items():
        entry = {"scenarios": sum(len(v) for v in by_round.values()), "rounds": len(by_round)}
        for metric in METRICS:
            per_round = {}
            for rid, rs in sorted(by_round.items()):
                vals = [float(r[metric]) for r in rs if r.get(metric) is not None]
                if vals:
                    per_round[MD[rid]] = mean(vals)
            if per_round:
                entry[metric] = {"mean_of_rounds": mean(per_round.values()), "per_round": per_round,
                                 "round_sd": pstdev(per_round.values()) if len(per_round) > 1 else 0.0}
        out["|".join(map(str, g))] = entry
    return out


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def squad_score(slots: Mapping[int, Slot], results: Mapping[int, dict]) -> int | None:
    """Bonus-free score with the unchanged autosub logic (score_squad); None when an outcome is unknown."""
    from types import SimpleNamespace
    sq = SimpleNamespace(starters={p: [i for i, s in sorted(slots.items()) if s == Slot(p, "starter")] for p in POSITIONS},
                         bench={p: next(i for i, s in slots.items() if s == Slot(p, "bench")) for p in POSITIONS})
    outcomes = {i: Outcome(bool(results[i]["appeared"]), results[i]["target_points"] if results[i]["appeared"] else None)
                for i in slots if i in results}
    return score_squad(sq, outcomes)["actual_bonus_free_squad_points"]


def run(wf_dir: str, tables_path: str, log=print) -> dict:
    tables = _load(tables_path)
    reference = {r["player_id"]: r for r in _load(os.path.join(wf_dir, "player_reference.json"))["rows"]}
    out = {"design": {"seed": SEED, "top_k": TOP_K, "budget": BUDGET, "max_per_club": MAX_PER_CLUB,
                      "high_score": HIGH_SCORE, "advanced": ADVANCED, "baselines": BASELINE_DEFINITIONS,
                      "sampled_squads": N_SAMPLED_SQUADS, "partial_per_squad": N_PARTIAL_PER_SQUAD,
                      "near_complete_per_squad": N_NEAR_COMPLETE_PER_SQUAD},
           "rounds": {}, "rows": [], "wa_rows": [], "scenarios": [], "impact": []}
    for rid in ROUNDS:
        rnd = tables["rounds"][str(rid)]
        # Outcomes are loaded here but only passed to `evaluate` and `squad_score`, after lists exist.
        results = {int(k): v for k, v in _load(os.path.join(wf_dir, f"r{rid}_results.json")).items()
                   if v["target_quality"] in VALID and v["target_points"] is not None}
        preds, features, players, pool = round_inputs(rnd, reference, results)
        ids = [p.id for p in pool]
        base = baseline_values(features, players, ids)
        if MD[rid] == 1:
            base = {k: v for k, v in base.items() if k not in NEEDS_CURRENT_SEASON}
        heuristic = {"price": {i: float(players[i].price) for i in ids}}
        if "baseline:form_x_reliability" in base:
            heuristic["form_x_reliability"] = {i: base["baseline:form_x_reliability"].get(i, 0.0) for i in ids}
        contexts = build_contexts(rid, pool, players, {m: preds[m] for m in ORIGINAL_SQUAD_MODELS}, heuristic)
        scenarios = build_scenarios(rid, contexts)
        legal_sets, reasons = {}, {}
        for sc in scenarios:
            legal_sets[sc.id], reasons[sc.id] = legal_candidates(sc, pool, players)
        methods = {**{m: preds[m] for m in ADVANCED}, **base}
        lists = {m: {sc.id: recommend(v, legal_sets[sc.id]) for sc in scenarios} for m, v in methods.items()}
        rows = evaluate(scenarios, lists, legal_sets, methods, results, players, pool)
        # Weighted Average, separately: every method re-ranked on the legal candidates WA scores.
        wa = preds["wa_uefa_v1_1"]
        wa_legal = {sc.id: [i for i in legal_sets[sc.id] if i in wa] for sc in scenarios}
        wa_methods = {**{m: preds[m] for m in ADVANCED}, "wa_uefa_v1_1": wa}
        wa_lists = {m: {sc.id: recommend(v, wa_legal[sc.id]) for sc in scenarios} for m, v in wa_methods.items()}
        wa_rows = evaluate(scenarios, wa_lists, wa_legal, wa_methods, results, players, pool)
        # Supplementary: complete-squad impact of each method's top-1 replacement (same outgoing player and slot).
        squads = dict(contexts)
        for sc in scenarios:
            if sc.type != "replacement" or not legal_sets[sc.id]:
                continue
            full = squads[sc.source]
            before = squad_score(full, results)
            for m in methods:
                top = lists[m][sc.id]
                if not top or before is None:
                    continue
                after = {**{i: s for i, s in full.items() if i != sc.outgoing}, top[0]: sc.target}
                score = squad_score(after, results)
                if score is not None:
                    out["impact"].append({"method": m, "round_id": rid, "scenario": sc.id, "source": sc.source.split(":")[0],
                                          "delta": score - before, "slot": sc.target.kind, "position": sc.target.position})
        constrained = {}
        for sc in scenarios:
            pos_pool = [p for p in pool if p.position == sc.target.position and p.id not in sc.squad]
            r = reasons[sc.id]
            constrained[sc.id] = {"club_limit_binding": r.get("club_limit", 0) > 0,
                                  "budget_tight": (len(legal_sets[sc.id]) / len(pos_pool) < 0.5) if pos_pool else False}
            out["scenarios"].append({"id": sc.id, "round_id": rid, "type": sc.type, "source": sc.source,
                                     "squad": list(sc.squad), "open_slots": [[s.position, s.kind] for s in sc.open_slots],
                                     "target": [sc.target.position, sc.target.kind], "outgoing": sc.outgoing,
                                     "remaining_budget": remaining_budget(sc.squad, players),
                                     "club_occupancy": {str(k): v for k, v in club_counts(sc.squad, players).items()},
                                     "n_legal": len(legal_sets[sc.id]), "exclusions": dict(reasons[sc.id]),
                                     **constrained[sc.id]})
        for r in rows:
            r.update(constrained[r["scenario"]])
        out["rows"] += rows
        out["wa_rows"] += wa_rows
        out["rounds"][str(rid)] = {"md": MD[rid], "pool": len(pool), "scenarios": len(scenarios),
                                   "scenarios_with_legal": sum(bool(v) for v in legal_sets.values()),
                                   "contexts": [c for c, _ in contexts], "methods": sorted(methods),
                                   "wa_covered_pool": sum(i in wa for i in ids),
                                   "squad_context_scores": {c: squad_score(s, results) for c, s in contexts}}
        log(f"MD{MD[rid]} pool={len(pool)} scenarios={len(scenarios)} rows={len(rows)}")
    rows = out["rows"]
    out["summary"] = {
        "overall": summarize(rows),
        "by_type": summarize(rows, lambda r: (r["type"],)),
        "by_position": summarize(rows, lambda r: (r["position"],)),
        "by_slot": summarize(rows, lambda r: (r["type"], r["slot"])),
        "by_source": summarize(rows, lambda r: (r["source"],)),
        "club_limit_binding": summarize([r for r in rows if r["club_limit_binding"]]),
        "budget_tight": summarize([r for r in rows if r["budget_tight"]]),
        "wa_population": summarize(out["wa_rows"]),
    }
    impact = defaultdict(lambda: defaultdict(list))
    for r in out["impact"]:
        impact[r["method"]][r["round_id"]].append(r["delta"])
    out["summary"]["squad_impact"] = {m: {"mean_of_rounds": mean(mean(v) for v in by.values()),
                                          "per_round": {MD[k]: mean(v) for k, v in sorted(by.items())},
                                          "n": sum(len(v) for v in by.values())} for m, by in impact.items()}
    return out


def top1_concentration(wf_dir: str, tables_path: str, benchmark_path: str) -> dict:
    """Replacement scenarios only (legality is immediate there): how many distinct players each method puts first
    per (round, position), and the outcome of its most-recommended player. Shows the effective sample behind Top-1."""
    tables, bench = _load(tables_path), _load(benchmark_path)
    reference = {r["player_id"]: r for r in _load(os.path.join(wf_dir, "player_reference.json"))["rows"]}
    out = {m: [] for m in ADVANCED}
    for rid in ROUNDS:
        results = {int(k): v for k, v in _load(os.path.join(wf_dir, f"r{rid}_results.json")).items()
                   if v["target_quality"] in VALID and v["target_points"] is not None}
        preds, _, players, pool = round_inputs(tables["rounds"][str(rid)], reference, results)
        legal = {}
        for s in bench["scenarios"]:
            if s["round_id"] == rid and s["type"] == "replacement":
                slot = Slot(*s["target"])
                sc = Scenario(s["id"], rid, "replacement", s["source"], tuple(s["squad"]), (slot,), slot, s["outgoing"])
                legal[sc] = legal_candidates(sc, pool, players)[0]
        for m in ADVANCED:
            tops = defaultdict(Counter)
            for sc, ids in legal.items():
                tops[sc.target.position][recommend(preds[m], ids)[0]] += 1
            for pos, c in sorted(tops.items()):
                pid, n = c.most_common(1)[0]
                out[m].append({"md": MD[rid], "position": pos, "scenarios": sum(c.values()), "distinct_top1": len(c),
                               "most_common_player": pid, "most_common_count": n,
                               "most_common_points": results[pid]["target_points"]})
    return out


def main(argv: list[str]) -> None:
    if argv[:1] == ["--concentration"]:
        wf_dir, tables_path, out_dir = argv[1:]
        report = top1_concentration(wf_dir, tables_path, os.path.join(out_dir, "recommendation_benchmark.json"))
        with open(os.path.join(out_dir, "top1_concentration.json"), "x", encoding="utf-8") as f:
            json.dump(report, f, sort_keys=True)
        print("wrote top1_concentration.json")
        return
    if len(argv) != 3:
        raise SystemExit(__doc__)
    wf_dir, tables_path, out_dir = argv
    report = run(wf_dir, tables_path, log=lambda m: print(m, flush=True))
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "recommendation_benchmark.json"), "x", encoding="utf-8") as f:
        json.dump(report, f, sort_keys=True, default=str)
    print("wrote recommendation_benchmark.json")


if __name__ == "__main__":
    main(sys.argv[1:])
