"""Three-model candidate population vs the four-model population (docs/three-model-population-comparison.md).

Research only, explicitly invoked, imported by nothing in the application:

    python -m app.prediction.population_comparison WALK_FORWARD_DIR FREEZES_DIR OUT_DIR

Only the candidate population changes. Predictions, the ensemble definitions (imported unchanged from
ensemble_experiment), the optimizer and the squad rules are exactly those of the earlier experiments.

* Population A: players with valid predictions from all four models (WA, GB v4, Two-Stage, Event): the historical
  comparison population.
* Population B: players with valid predictions from GB v4, Two-Stage and Event (WA does not constrain it); the
  primary population, identical for all five methods.
* Population C: each advanced model's own coverage (diagnostic).

Every population is restricted to valid candidates: players in the season reference (frozen pool for MD5/MD6,
documented season-level pool for MD1-MD4) with a position, price and club, and a verified outcome.
"""
from __future__ import annotations

import json
import os
import sys
from statistics import mean, median

from scipy.stats import kendalltau

from .ensemble_experiment import (MD, MEMBERS, MODELS, POS, ROUNDS, consensus, covered, equal_ensemble, load_round,
                                  prediction_metrics, robustness, select_squad)

ADVANCED = ("gb_v4", "gb_v4_two_stage", "event_v3")
METHODS = ADVANCED + ("ensemble_equal_v1", "ensemble_consensus_v1")
POINT_VALUED = ADVANCED + ("ensemble_equal_v1",)
RELEVANT_K = {"GK": 8, "DEF": 20, "MID": 20, "FWD": 12}  # realistic candidates, as in the within-position study


def valid_candidate(pid: int, reference: dict, results: dict) -> bool:
    r = reference.get(pid)
    return (r is not None and r.get("position_code") in POS and bool(r.get("price")) and r.get("team_id") is not None
            and pid in results)


def populations(preds: dict, reference: dict, results: dict) -> dict:
    ok = lambda ids: sorted(i for i in ids if valid_candidate(i, reference, results))  # noqa: E731
    out = {"A": ok(covered(preds, MODELS)), "B": ok(covered(preds, MEMBERS))}
    for m in ADVANCED:
        out[f"C:{m}"] = ok(preds[m])
    return out


def method_values(preds: dict, ids: list[int], method: str) -> dict[int, float]:
    if method == "ensemble_equal_v1":
        return equal_ensemble(preds, MEMBERS, ids)
    if method == "ensemble_consensus_v1":
        return consensus(preds, ids)  # percentiles over the evaluated population: changes with the population
    return {i: preds[method][i] for i in ids}


def rank_metrics(values: dict[int, float], results: dict, ids: list[int], position: dict[int, str]) -> dict:
    """Rank-only metrics, valid for both point-valued and percentile-valued scores."""
    v, a = [values[i] for i in ids], [results[i]["target_points"] for i in ids]
    out = {"kendall_tau_b": float(kendalltau(v, a).statistic)}
    for p in POS.values():
        g = [i for i in ids if position[i] == p]
        out[f"kendall_{p}"] = float(kendalltau([values[i] for i in g], [results[i]["target_points"] for i in g]).statistic)
    return out


def compare_squads(a: dict, b: dict, added: set[int]) -> dict:
    return {"actual_A": a["actual"], "actual_B": b["actual"], "population_effect": b["actual"] - a["actual"],
            "predicted_xi_A": a["predicted_starting_xi"], "predicted_xi_B": b["predicted_starting_xi"],
            "predicted_xi_change": round(b["predicted_starting_xi"] - a["predicted_starting_xi"], 6),
            "starters_in": sorted(set(b["starters"]) - set(a["starters"])),
            "starters_out": sorted(set(a["starters"]) - set(b["starters"])),
            "same_starting_xi": set(a["starters"]) == set(b["starters"]), "same_squad": set(a["players"]) == set(b["players"]),
            "formation_A": a["formation"], "formation_B": b["formation"], "cost_A": a["cost"], "cost_B": b["cost"],
            "max_per_club_A": a["max_per_club"], "max_per_club_B": b["max_per_club"],
            "new_candidates_in_squad": sorted(set(b["players"]) & added),
            "new_candidates_in_xi": sorted(set(b["starters"]) & added),
            "substitutions_A": a["substitutions"], "substitutions_B": b["substitutions"],
            "substitute_points_A": a["substitute_points"], "substitute_points_B": b["substitute_points"]}


def evaluate_round(rnd: dict, reference: dict) -> dict:
    preds, results = rnd["predictions"], rnd["results"]
    pops = populations(preds, reference, results)
    position = {i: POS[reference[i]["position_code"]] for i in pops["B"]}
    added = set(pops["B"]) - set(pops["A"])
    out = {"round_id": rnd["round_id"], "md": MD[rnd["round_id"]], "source": rnd["source"],
           "sizes": {k: len(v) for k, v in pops.items()}, "added": sorted(added),
           "added_by_position": {p: sum(1 for i in added if position[i] == p) for p in POS.values()},
           "c_equals_b": {m: pops[f"C:{m}"] == pops["B"] for m in ADVANCED}, "squads": {}, "metrics": {}, "compare": {}}
    # Newly available realistic candidates: in B \ A and within a method's top-K of their position on population B.
    out["added_high_ranked"] = {}
    for m in METHODS:
        vals = method_values(preds, pops["B"], m)
        hi = set()
        for p, k in RELEVANT_K.items():
            hi |= set(sorted((i for i in pops["B"] if position[i] == p), key=lambda i: (-vals[i], i))[:k])
        out["added_high_ranked"][m] = sorted(hi & added)
    for pop in ("A", "B"):
        ids = pops[pop]
        out["squads"][pop] = {}
        methods = (("wa_uefa_v1_1",) + METHODS) if pop == "A" else METHODS
        for m in methods:
            vals = method_values(preds, ids, m)
            out["squads"][pop][m] = select_squad(vals, ids, reference, results)
    out["squads"]["C"] = {m: select_squad(method_values(preds, pops[f"C:{m}"], m), pops[f"C:{m}"], reference, results)
                          for m in ADVANCED}
    for m in METHODS:
        vals = method_values(preds, pops["B"], m)
        met = prediction_metrics(vals, results, pops["B"], position, points=m in POINT_VALUED)
        met.update(rank_metrics(vals, results, pops["B"], position))
        out["metrics"][m] = met
        out["compare"][m] = compare_squads(out["squads"]["A"][m], out["squads"]["B"][m], added)
    out["xi_positions_B"] = {m: {p: sum(1 for l in out["squads"]["B"][m]["starter_lines"] if l["position"] == p)
                                 for p in POS.values()} for m in METHODS}
    return out


def leaderboard(rounds: list[dict], pop: str, methods) -> dict:
    scores = {m: [r["squads"][pop][m]["actual"] for r in rounds] for m in methods}
    totals = {m: sum(v) for m, v in scores.items()}
    order = lambda drop: sorted(methods, key=lambda m: (-(totals[m] - (scores[m][drop] if drop is not None else 0)), m))  # noqa: E731
    return {"scores": scores, "totals": totals, "mean_per_md": {m: totals[m] / len(rounds) for m in methods},
            "ranking": order(None), "ranking_without_md": {str(i + 1): order(i) for i in range(len(rounds))}}


def summarize(rounds: list[dict]) -> dict:
    a = leaderboard(rounds, "A", ("wa_uefa_v1_1",) + METHODS)
    b = leaderboard(rounds, "B", METHODS)
    best = max(ADVANCED, key=lambda m: (b["totals"][m], m))
    return {"A": a, "B": b, "C": leaderboard(rounds, "C", ADVANCED), "strongest_individual_B": best,
            "robustness_B_vs_strongest": {m: robustness({m: b["scores"][m], best: b["scores"][best]}, m)[best]
                                          for m in METHODS if m != best},
            "robustness_B_all_pairs": {m: robustness(b["scores"], m) for m in METHODS},
            "population_effect": {m: [r["compare"][m]["population_effect"] for r in rounds] for m in METHODS}}


def run(wf_dir: str, fz_dir: str) -> dict:
    with open(os.path.join(wf_dir, "player_reference.json"), encoding="utf-8") as f:
        reference = {r["player_id"]: r for r in json.load(f)["rows"]}
    rounds = [evaluate_round(load_round(wf_dir, fz_dir, r), reference) for r in ROUNDS]
    return {"rounds": rounds, "summary": summarize(rounds)}


def main(argv: list[str]) -> None:
    if len(argv) != 3:
        raise SystemExit(__doc__)
    wf_dir, fz_dir, out_dir = argv
    report = run(wf_dir, fz_dir)
    os.makedirs(out_dir, exist_ok=False)
    with open(os.path.join(out_dir, "population_comparison.json"), "x", encoding="utf-8") as f:
        json.dump(report, f, indent=1, sort_keys=True)
    for pop in ("A", "B", "C"):
        print(pop, report["summary"][pop]["scores"], report["summary"][pop]["totals"])


if __name__ == "__main__":
    main(sys.argv[1:])
