"""Within-position ranking and legal-squad selection diagnostics on season 12 (docs/within-position-ranking-analysis.md).

Research only: nothing in the prediction pipeline, freezes or API imports this module.

Usage (from backend/):
    python -m app.prediction.within_position_study features FEATURES_JSON
        read-only export of the pd_v1 pre-cutoff history features for season 12 rounds 285-290
    python -m app.prediction.within_position_study run WALK_FORWARD_DIR FREEZES_DIR FEATURES_JSON OUT_DIR

Inputs are only read: the private walk-forward outputs (MD1-MD4 reference replays and verified results) and the
original MD5/MD6 freezes. Predictions are never changed. Every squad, including every counterfactual, comes from the
unchanged exact optimizer on the common candidate population of the round; a counterfactual only removes a player
from the pool (forced exclusion) or adds a constant to one player's value so that the optimizer must start him
(forced inclusion). Objective values are always recomputed with the original predictions, and every counterfactual
squad is re-checked with `check_squad` against the original candidates. Actual results are used only to score squads
after the fact.
"""
from __future__ import annotations

import json
import math
import os
import random
import sys
from collections import defaultdict
from itertools import combinations
from statistics import mean, median

from scipy.stats import kendalltau, spearmanr

from .squad_optimizer import (POSITIONS, Candidate, Outcome, Stage, check_squad, hindsight_optimum, optimize_squad,
                              rules_for_stage, score_squad)

MODELS = ("wa_uefa_v1_1", "gb_v4", "gb_v4_two_stage", "event_v3")
ROUNDS = (285, 286, 287, 288, 289, 290)
FREEZES = {289: "freeze_s12_r5_20261124T100643+0200_74c96a09548b.json",
           290: "freeze_s12_r6_20261208T111514+0200_8666a422fb64.json"}
POS = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}
BUDGET = 120_000_000
VALID = ("official", "reconstructed_validated_rules", "no_appearance")
MD = {r: i + 1 for i, r in enumerate(ROUNDS)}
# Realistic starting candidates: each model's top-K players per position by its own prediction, K = 4 x the squad
# slots of that position (2/5/5/3). Fixed before any outcome was inspected.
RELEVANT_K = {"GK": 8, "DEF": 20, "MID": 20, "FWD": 12}
FORCE = 1000.0  # added to one player's value to force him into the starting XI; removed from every reported objective
# Pre-registered classes for the predicted-objective cost of an alternative (points of predicted starting XI).
NEAR_TIE, PLAUSIBLE = 0.5, 2.0
HIGH = (8, 10)
FEATURES = ("points_avg_known", "prev_points_avg_known", "form_last3_points_avg", "apps", "prev_apps", "start_rate",
            "minutes_per_app", "appearance_rate", "points_coverage", "team_weighted_strength",
            "team_uefa_official_coefficient", "team_goals_for_per_match", "team_goals_against_per_match",
            "opp_weighted_strength_mean", "opp_goals_against_per_match_mean", "opp_goals_for_per_match_mean")


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_round(wf_dir: str, fz_dir: str, round_id: int) -> dict:
    """Predictions by model (MD1-MD4: walk-forward reference replays; MD5/MD6: original freezes) and verified results."""
    if round_id in FREEZES:
        models, source = _load(os.path.join(fz_dir, FREEZES[round_id]))["payload"]["models"], "original_freeze"
    else:
        models = _load(os.path.join(wf_dir, f"r{round_id}_reference_replay_predictions.json"))["models"]
        source = "reference_walk_forward"
    preds = {n: {p["player_id"]: p for p in models[n]["predictions"]
                 if not p["abstained"] and p["expected_points"] is not None and math.isfinite(p["expected_points"])}
             for n in MODELS}
    results = {int(k): v for k, v in _load(os.path.join(wf_dir, f"r{round_id}_results.json")).items()
               if v["target_quality"] in VALID and v["target_points"] is not None}
    return {"round_id": round_id, "source": source, "predictions": preds, "results": results}


# --------------------------------------------------------------------------------------------------- ranking metrics

def pairwise_accuracy(pred: list[float], actual: list[float], pairs=None) -> tuple[float | None, int]:
    """Share of player pairs with different actual points that the prediction orders correctly. Pairs tied on actual
    points are skipped; a predicted tie counts 0.5. Returns (accuracy, number of scored pairs)."""
    good = n = 0.0
    for i, j in (pairs if pairs is not None else combinations(range(len(pred)), 2)):
        if actual[i] == actual[j]:
            continue
        n += 1
        d = (pred[i] - pred[j]) * (actual[i] - actual[j])
        good += 1.0 if d > 0 else 0.5 if pred[i] == pred[j] else 0.0
    return (good / n if n else None), int(n)


def rank_corr(pred: list[float], actual: list[float]) -> dict:
    """Spearman (average ranks) and Kendall tau-b (tie-corrected); None when undefined (constant input or n < 3)."""
    if len(pred) < 3 or len(set(pred)) < 2 or len(set(actual)) < 2:
        return {"spearman": None, "kendall_tau_b": None}
    return {"spearman": float(spearmanr(pred, actual).statistic), "kendall_tau_b": float(kendalltau(pred, actual).statistic)}


def top_k_quality(pred: dict[int, float], actual: dict[int, float], k: int) -> dict | None:
    """Model top-k (ties broken by player id) vs the hindsight top-k of the same pool. The hindsight set includes every
    player tied with the k-th best actual score, so ties never count against the model."""
    ids = sorted(pred)
    if len(ids) < k:
        return None
    chosen = sorted(ids, key=lambda i: (-pred[i], i))[:k]
    best = sorted((actual[i] for i in ids), reverse=True)
    threshold = best[k - 1]
    hits = sum(1 for i in chosen if actual[i] >= threshold)
    got, ideal = sum(actual[i] for i in chosen), sum(best[:k])
    return {"k": k, "precision": hits / k, "actual_points": got, "best_points": ideal,
            "capture": got / ideal if ideal > 0 else None, "mean_pred": mean(pred[i] for i in chosen),
            "mean_actual": got / k}


def position_ranking(pred: dict[int, float], actual: dict[int, float], appeared: dict[int, bool],
                     price: dict[int, int], k_rel: int) -> dict:
    ids = sorted(pred)
    order = sorted(ids, key=lambda i: (-pred[i], i))
    rel = order[:k_rel]
    app = [i for i in ids if appeared[i]]
    out = {"n": len(ids), "n_appeared": len(app), "n_relevant": len(rel)}
    for name, group in (("all", ids), ("appeared", app), ("relevant", rel),
                        ("relevant_appeared", [i for i in rel if appeared[i]])):
        p, a = [pred[i] for i in group], [actual[i] for i in group]
        acc, npairs = pairwise_accuracy(p, a)
        out[name] = {**rank_corr(p, a), "pairwise_accuracy": acc, "pairs": npairs, "n": len(group)}
    # Pairs inside the realistic candidate set, split by how close the predictions / prices are.
    p, a, pr = [pred[i] for i in rel], [actual[i] for i in rel], [price[i] for i in rel]
    allp = list(combinations(range(len(rel)), 2))
    for name, sel in (("similar_pred_lt_0_5", [(i, j) for i, j in allp if abs(p[i] - p[j]) < 0.5]),
                      ("distinct_pred_ge_2", [(i, j) for i, j in allp if abs(p[i] - p[j]) >= 2.0]),
                      ("same_price", [(i, j) for i, j in allp if pr[i] == pr[j]]),
                      ("price_gap_ge_2m", [(i, j) for i, j in allp if abs(pr[i] - pr[j]) >= 2_000_000])):
        acc, npairs = pairwise_accuracy(p, a, sel)
        out[name] = {"pairwise_accuracy": acc, "pairs": npairs}
    for k in (5, 10):
        out[f"top{k}"] = top_k_quality(pred, actual, k)
    # Ranking among price tiers (terciles of the position's price distribution) for players who appeared.
    tiers = {}
    if app:
        cuts = sorted(price[i] for i in app)
        lo, hi = cuts[len(cuts) // 3], cuts[(2 * len(cuts)) // 3]
        for name, g in (("cheap", [i for i in app if price[i] < lo]), ("mid", [i for i in app if lo <= price[i] < hi]),
                        ("expensive", [i for i in app if price[i] >= hi])):
            tiers[name] = {"n": len(g), **rank_corr([pred[i] for i in g], [actual[i] for i in g])}
    out["price_tiers_appeared"] = tiers
    out["top_ranked"] = [{"player_id": i, "rank": r + 1, "pred": pred[i], "actual": actual[i], "appeared": appeared[i],
                          "price": price[i]} for r, i in enumerate(order[:5])]
    return out


# ------------------------------------------------------------------------------------------------- squads and solves

class RoundContext:
    """One round, one model: original predictions on the round's common population, outcomes and the baseline squad."""

    def __init__(self, rnd: dict, reference: dict, model: str):
        preds, results = rnd["predictions"], rnd["results"]
        self.round_id, self.model, self.source = rnd["round_id"], model, rnd["source"]
        self.ids = sorted(pid for pid in set.intersection(*(set(preds[n]) for n in MODELS))
                          if pid in results and pid in reference)
        ref = {pid: reference[pid] for pid in self.ids}
        self.pos = {pid: POS[ref[pid]["position_code"]] for pid in self.ids}
        self.price = {pid: int(ref[pid]["price"]) for pid in self.ids}
        self.club = {pid: ref[pid]["team_id"] for pid in self.ids}
        self.pred = {pid: float(preds[model][pid]["expected_points"]) for pid in self.ids}
        self.p = {pid: preds[model][pid].get("appearance_probability") for pid in self.ids}
        self.actual = {pid: results[pid]["target_points"] for pid in self.ids}
        self.appeared = {pid: bool(results[pid]["appeared"]) for pid in self.ids}
        self.outcomes = {pid: Outcome(self.appeared[pid], self.actual[pid] if self.appeared[pid] else None) for pid in self.ids}
        self.rules = rules_for_stage(Stage.LEAGUE_PHASE, BUDGET)
        self.candidates = {pid: Candidate(pid, self.pos[pid], self.price[pid], self.club[pid], self.pred[pid]) for pid in self.ids}
        self.base = self.solve()
        self.base_squad = self._last_squad

    def solve(self, include: int | None = None, exclude: tuple[int, ...] = ()) -> dict:
        excluded = set(exclude)
        cands = [Candidate(c.player_id, c.position, c.price, c.club_id, c.predicted + (FORCE if c.player_id == include else 0.0))
                 for pid, c in self.candidates.items() if pid not in excluded]
        squad = optimize_squad(cands, self.rules)
        self._last_squad = squad
        problems = check_squad(squad, {pid: c for pid, c in self.candidates.items() if pid not in excluded})
        if problems:
            raise AssertionError(f"illegal counterfactual squad: {problems}")
        starters = [pid for p in POSITIONS for pid in squad.starters[p]]
        players = squad.player_ids()
        score = score_squad(squad, self.outcomes)
        return {"starters": starters, "players": players, "formation": squad.formation, "cost": squad.cost,
                "clubs": dict(squad.club_counts), "forced_started": include is None or include in starters,
                "predicted_xi": sum(self.pred[i] for i in starters),
                "actual": score["actual_bonus_free_squad_points"], "actual_starting_xi": score["actual_starting_xi"],
                "substitutions": score["substitutions"]}

    def compare(self, alt: dict) -> dict:
        b = self.base
        full_clubs = sorted(c for c, n in alt["clubs"].items() if n >= self.rules.max_per_club)
        return {"predicted_cost": round(alt["predicted_xi"] - b["predicted_xi"], 6), "actual_delta": alt["actual"] - b["actual"],
                "cost_delta": alt["cost"] - b["cost"], "remaining_budget": BUDGET - alt["cost"],
                "formation": alt["formation"], "formation_changed": alt["formation"] != b["formation"],
                "starters_in": sorted(set(alt["starters"]) - set(b["starters"])),
                "starters_out": sorted(set(b["starters"]) - set(alt["starters"])),
                "squad_changes": len(set(alt["players"]) - set(b["players"])), "clubs_at_limit": full_clubs,
                "class": plausibility(alt["predicted_xi"] - b["predicted_xi"])}


def plausibility(cost: float) -> str:
    c = -cost
    return "near_tie" if c <= NEAR_TIE else "plausible_disagreement" if c <= PLAUSIBLE else "clearly_inferior_pre_matchday"


def player_row(ctx: RoundContext, pid: int, rank: dict) -> dict:
    return {"player_id": pid, "position": ctx.pos[pid], "pred": ctx.pred[pid], "p": ctx.p[pid], "actual": ctx.actual[pid],
            "appeared": ctx.appeared[pid], "price": ctx.price[pid], "club": ctx.club[pid], "position_rank": rank[pid]}


def position_ranks(ctx: RoundContext) -> dict[int, int]:
    out = {}
    for p in POSITIONS:
        ids = sorted((i for i in ctx.ids if ctx.pos[i] == p), key=lambda i: (-ctx.pred[i], i))
        out.update({pid: r + 1 for r, pid in enumerate(ids)})
    return out


def selection_diagnostics(ctx: RoundContext, alternatives: int = 3) -> dict:
    """Starter-by-starter: forced exclusion, then forced swaps to the model's next-best same-position players and to
    the best hindsight same-position non-starter (diagnostic only). Plus every 8+/10+ performer forced into the XI."""
    rank = position_ranks(ctx)
    base = ctx.base
    starters = []
    for s in base["starters"]:
        excl = ctx.compare(ctx.solve(exclude=(s,)))
        same = sorted((i for i in ctx.ids if ctx.pos[i] == ctx.pos[s] and i not in base["starters"]), key=lambda i: (-ctx.pred[i], i))
        options = [(i, "model_next_best") for i in same[:alternatives]]
        hind = max(same, key=lambda i: (ctx.actual[i], ctx.pred[i], -i))
        if hind not in dict(options):
            options.append((hind, "hindsight_best_same_position"))
        swaps = []
        for alt, why in options:
            sol = ctx.solve(include=alt, exclude=(s,))
            swaps.append({**player_row(ctx, alt, rank), "why": why, "legal": sol["forced_started"],
                          "pred_gap_vs_starter": ctx.pred[alt] - ctx.pred[s], "price_gap_vs_starter": ctx.price[alt] - ctx.price[s],
                          "same_club_as_starter": ctx.club[alt] == ctx.club[s], **ctx.compare(sol)})
        starters.append({**player_row(ctx, s, rank), "underperformed": (not ctx.appeared[s]) or ctx.actual[s] <= ctx.pred[s] - 3,
                         "exclusion": excl, "swaps": swaps})
    high = []
    in_xi = set(base["starters"])
    for pid in sorted(ctx.ids, key=lambda i: (-ctx.actual[i], i)):
        if ctx.actual[pid] < HIGH[0]:
            break
        weakest = min((i for i in in_xi if ctx.pos[i] == ctx.pos[pid]), key=lambda i: ctx.pred[i], default=None)
        row = {**player_row(ctx, pid, rank), "status": "starter" if pid in in_xi else "bench" if pid in base["players"] else "not_selected",
               "unconstrained_cost": (min(0.0, ctx.pred[pid] - ctx.pred[weakest]) if weakest is not None else None)}
        if pid not in in_xi:
            sol = ctx.solve(include=pid)
            row.update({"legal": sol["forced_started"], **ctx.compare(sol)})
        high.append(row)
    return {"starters": starters, "high_scorers": high}


def regret(ctx: RoundContext, cap: float | None) -> dict:
    """Hindsight optimum minus the baseline squad, optionally with every actual score capped (diagnostic of how much
    regret comes from exceptional performances). Uses the same pool and rules."""
    outcomes = ctx.outcomes if cap is None else {
        pid: Outcome(o.played, min(o.points, cap) if o.points is not None else None) for pid, o in ctx.outcomes.items()}
    _, info = hindsight_optimum(list(ctx.candidates.values()), outcomes, ctx.rules)
    got = score_squad(ctx.base_squad, outcomes)["actual_bonus_free_squad_points"]
    return {"cap": cap, "hindsight": info["score"]["actual_bonus_free_squad_points"], "exact": info["exact"], "model": got,
            "regret": info["score"]["actual_bonus_free_squad_points"] - got}


# ------------------------------------------------------------------------------------------------- failure patterns

def feature_associations(ctxs: list[RoundContext], features: dict, k_rel=RELEVANT_K) -> list[dict]:
    """Within each (model, round, position) realistic candidate set: Spearman of each pre-cutoff feature with the
    residual (actual - predicted). A feature the model already uses correctly shows ~0; a consistent sign across rounds
    marks a candidate systematic ranking error."""
    rows = []
    for ctx in ctxs:
        feats = features.get(str(ctx.round_id), {})
        for p in POSITIONS:
            rel = sorted((i for i in ctx.ids if ctx.pos[i] == p), key=lambda i: (-ctx.pred[i], i))[:k_rel[p]]
            resid = {i: ctx.actual[i] - ctx.pred[i] for i in rel}
            extra = {"price": {i: ctx.price[i] for i in rel}, "appearance_probability": {i: ctx.p[i] for i in rel}}
            for f in FEATURES + tuple(extra):
                vals = extra[f] if f in extra else {i: (feats.get(str(i)) or {}).get(f) for i in rel}
                ok = [i for i in rel if isinstance(vals.get(i), (int, float)) and math.isfinite(vals[i])]
                x, y = [vals[i] for i in ok], [resid[i] for i in ok]
                if len(ok) < 6 or len(set(x)) < 2 or len(set(y)) < 2:
                    continue
                rows.append({"model": ctx.model, "round_id": ctx.round_id, "position": p, "feature": f, "n": len(ok),
                             "spearman_with_residual": float(spearmanr(x, y).statistic)})
    return rows


def summarize_associations(rows: list[dict], reps: int = 2000, seed: int = 7) -> list[dict]:
    """Mean association per (model, feature) across round x position cells, with a round-cluster bootstrap CI and the
    number of rounds whose mean has the same sign as the pooled mean."""
    rng = random.Random(seed)
    groups = defaultdict(lambda: defaultdict(list))
    for r in rows:
        groups[(r["model"], r["feature"])][r["round_id"]].append(r["spearman_with_residual"])
    out = []
    for (model, feat), by_round in sorted(groups.items()):
        rounds = sorted(by_round)
        pooled = mean(v for r in rounds for v in by_round[r])
        boots = []
        for _ in range(reps):
            pick = [rng.choice(rounds) for _ in rounds]
            boots.append(mean(v for r in pick for v in by_round[r]))
        boots.sort()
        means = [mean(by_round[r]) for r in rounds]
        out.append({"model": model, "feature": feat, "mean": pooled, "ci95": [boots[int(0.025 * reps)], boots[int(0.975 * reps) - 1]],
                    "rounds": len(rounds), "rounds_same_sign": sum(1 for m in means if m * pooled > 0), "cells": sum(map(len, by_round.values()))})
    return out


def bootstrap_rounds(values: dict[int, float], reps: int = 2000, seed: int = 11) -> list[float] | None:
    rng = random.Random(seed)
    rounds = sorted(k for k, v in values.items() if v is not None)
    if len(rounds) < 2:
        return None
    boots = sorted(mean(values[rng.choice(rounds)] for _ in rounds) for _ in range(reps))
    return [boots[int(0.025 * reps)], boots[int(0.975 * reps) - 1]]


# ------------------------------------------------------------------------------------------------------------- runner

def run(wf_dir: str, fz_dir: str, features: dict, log=print) -> dict:
    reference = {r["player_id"]: r for r in _load(os.path.join(wf_dir, "player_reference.json"))["rows"]}
    rounds = [load_round(wf_dir, fz_dir, r) for r in ROUNDS]
    ctxs, out = [], {"ranking": [], "selection": [], "regret": [], "baseline": {}}
    for rnd in rounds:
        for model in MODELS:
            ctx = RoundContext(rnd, reference, model)
            ctxs.append(ctx)
            out["baseline"].setdefault(model, {})[str(MD[ctx.round_id])] = {
                "round_id": ctx.round_id, "source": ctx.source, "common": len(ctx.ids), "actual": ctx.base["actual"],
                "predicted_xi": ctx.base["predicted_xi"], "formation": ctx.base["formation"], "cost": ctx.base["cost"],
                "starters": ctx.base["starters"], "players": ctx.base["players"]}
            for p in POSITIONS:
                ids = [i for i in ctx.ids if ctx.pos[i] == p]
                out["ranking"].append({"model": model, "round_id": ctx.round_id, "md": MD[ctx.round_id], "position": p,
                                       **position_ranking({i: ctx.pred[i] for i in ids}, {i: ctx.actual[i] for i in ids},
                                                          ctx.appeared, ctx.price, RELEVANT_K[p])})
            log(f"MD{MD[ctx.round_id]} {model}: baseline {ctx.base['actual']} - counterfactuals")
            out["selection"].append({"model": model, "round_id": ctx.round_id, "md": MD[ctx.round_id], "source": ctx.source,
                                     "baseline_actual": ctx.base["actual"], **selection_diagnostics(ctx)})
            out["regret"].append({"model": model, "round_id": ctx.round_id, "md": MD[ctx.round_id],
                                  "uncapped": regret(ctx, None), "capped_at_7": regret(ctx, 7)})
    assoc = feature_associations(ctxs, features)
    out["feature_associations"] = {"cells": assoc, "summary": summarize_associations(assoc)}
    out["settings"] = {"relevant_k": RELEVANT_K, "force": FORCE, "near_tie": NEAR_TIE, "plausible": PLAUSIBLE, "high": HIGH,
                       "features": FEATURES, "rounds": list(ROUNDS), "models": list(MODELS)}
    return out


async def export_features(path: str) -> int:
    """Read-only export of pd_v1 history features for season 12, rounds 285-290. Rows whose history reaches the
    round's cutoff are refused (every feature must predate the cutoff)."""
    from app.core.config import settings
    from app.core.database import create_client
    client = create_client(settings)
    db = client[settings.mongodb_database]
    out, n = {}, 0
    async for row in db.prediction_features.find({"season_id": 12, "round_id": {"$in": list(ROUNDS)}, "dataset_version": "pd_v1"}):
        msk = row.get("max_source_kickoff")
        if msk is not None and msk >= row["cutoff_at"]:
            raise AssertionError(f"feature row {row['player_id']}/{row['round_id']} uses data after its cutoff")
        out.setdefault(str(row["round_id"]), {})[str(row["player_id"])] = {f: row.get(f) for f in FEATURES}
        n += 1
    with open(path, "x", encoding="utf-8") as f:
        json.dump(out, f, sort_keys=True)
    return n


def main(argv: list[str]) -> None:
    if argv[:1] == ["features"] and len(argv) == 2:
        import asyncio
        print(f"exported {asyncio.run(export_features(argv[1]))} feature rows")
    elif argv[:1] == ["run"] and len(argv) == 5:
        wf_dir, fz_dir, feat_path, out_dir = argv[1:]
        report = run(wf_dir, fz_dir, _load(feat_path), log=lambda m: print(m, flush=True))
        os.makedirs(out_dir, exist_ok=False)
        with open(os.path.join(out_dir, "within_position_study.json"), "x", encoding="utf-8") as f:
            json.dump(report, f, indent=1, sort_keys=True)
        print("done")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
