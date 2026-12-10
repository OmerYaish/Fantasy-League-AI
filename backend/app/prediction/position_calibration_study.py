"""Walk-forward study of position_calibration_v1 on season 12 (docs/position-calibration-research.md).

Usage (from backend/):
    python -m app.prediction.position_calibration_study WALK_FORWARD_DIR FREEZES_DIR OUT_DIR

Inputs are only read: the private walk-forward outputs (MD1-MD4 reference replays and results) and the original
MD5/MD6 freezes. No database access. OUT_DIR must not exist; one JSON file is written there exclusively.

For every model and every evaluated round k, the calibration is fitted only on that model's out-of-sample predictions
for rounds before k (MD1-MD4 replays, the MD5 freeze for MD6) and applied to round k's predictions. Baseline and
calibrated squads use the identical common candidate population, the unchanged exact optimizer and Sport5 autosubs.
"""
from __future__ import annotations

import json
import math
import os
import sys
from statistics import mean

from .metrics import mae, rmse, spearman
from .position_calibration import METHODS, Residual, fit
from .squad_optimizer import Candidate, Outcome, Stage, optimize_squad, rules_for_stage, score_squad

MODELS = ("wa_uefa_v1_1", "gb_v4", "gb_v4_two_stage", "event_v3")
ROUNDS = (285, 286, 287, 288, 289, 290)
FREEZES = {289: "freeze_s12_r5_20261124T100643+0200_74c96a09548b.json",
           290: "freeze_s12_r6_20261208T111514+0200_8666a422fb64.json"}
POS = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}
BUDGET = 120_000_000
VALID = ("official", "reconstructed_validated_rules", "no_appearance")


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_round(wf_dir: str, fz_dir: str, round_id: int) -> dict:
    """Predictions (by model), verified results and the season reference for one round."""
    if round_id in FREEZES:
        models = _load(os.path.join(fz_dir, FREEZES[round_id]))["payload"]["models"]
        source = "original_freeze"
    else:
        models = _load(os.path.join(wf_dir, f"r{round_id}_reference_replay_predictions.json"))["models"]
        source = "reference_walk_forward"
    preds = {n: {p["player_id"]: p for p in models[n]["predictions"]
                 if not p["abstained"] and p["expected_points"] is not None and math.isfinite(p["expected_points"])}
             for n in MODELS}
    results = {int(k): v for k, v in _load(os.path.join(wf_dir, f"r{round_id}_results.json")).items()
               if v["target_quality"] in VALID and v["target_points"] is not None}
    return {"round_id": round_id, "source": source, "predictions": preds, "results": results}


def residuals(rnd: dict, model: str, reference: dict) -> list[Residual]:
    out = []
    for pid, p in rnd["predictions"][model].items():
        t = rnd["results"].get(pid)
        if t is None or pid not in reference:
            continue
        out.append(Residual(rnd["round_id"], POS[reference[pid]["position_code"]], p["expected_points"], t["target_points"],
                            bool(t["appeared"]), p.get("appearance_probability"), p.get("points_given_appearance")))
    return out


def evaluate_round(rnd: dict, history: list[dict], reference: dict, model: str, method: str) -> dict:
    preds, results = rnd["predictions"], rnd["results"]
    common = sorted(pid for pid in set.intersection(*(set(preds[n]) for n in MODELS)) if pid in results and pid in reference)
    decomposed = all(preds[model][pid].get("points_given_appearance") is not None for pid in common)
    train = [r for h in history for r in residuals(h, model, reference)]
    cal = fit(train, method, decomposed, before_round=rnd["round_id"], round_order={r: i for i, r in enumerate(ROUNDS)})
    values = {}
    for pid in common:
        p = preds[model][pid]
        values[pid] = cal.apply(POS[reference[pid]["position_code"]], p["expected_points"], p.get("appearance_probability"),
                                p.get("points_given_appearance"))
    actual = [results[pid]["target_points"] for pid in common]
    pv = [values[pid] for pid in common]
    top = sorted(common, key=lambda i: (-values[i], i))[:11]
    best = sorted(actual, reverse=True)[:11]
    cands = [Candidate(pid, POS[reference[pid]["position_code"]], int(reference[pid]["price"]), reference[pid]["team_id"],
                       float(values[pid])) for pid in common]
    squad = optimize_squad(cands, rules_for_stage(Stage.LEAGUE_PHASE, BUDGET))
    outcomes = {pid: Outcome(bool(results[pid]["appeared"]), results[pid]["target_points"] if results[pid]["appeared"] else None)
                for pid in common}
    score = score_squad(squad, outcomes)
    by_pos = {}
    for pos in POS.values():
        ids = [i for i in common if POS[reference[i]["position_code"]] == pos]
        by_pos[pos] = {"n": len(ids), "bias": mean(values[i] - results[i]["target_points"] for i in ids) if ids else None,
                       "mae": mean(abs(values[i] - results[i]["target_points"]) for i in ids) if ids else None}
    return {
        "model": model, "method": method, "round_id": rnd["round_id"], "source": rnd["source"], "common": len(common),
        "calibration": cal.as_dict(),
        "metrics": {"mae": mae(pv, actual), "rmse": rmse(pv, actual), "spearman": spearman(pv, actual),
                    "top11_points": sum(results[i]["target_points"] for i in top), "top11_best": sum(best),
                    "by_position": by_pos},
        "squad": {"formation": squad.formation, "cost": squad.cost, "players": squad.player_ids(),
                  "starters": [pid for v in squad.starters.values() for pid in v],
                  "predicted_starting_xi": squad.predicted_starting_xi,
                  "actual_starting_xi": score["actual_starting_xi"], "actual_squad_points": score["actual_bonus_free_squad_points"],
                  "substitutions": score["substitutions"]},
    }


def run(wf_dir: str, fz_dir: str) -> dict:
    reference = {r["player_id"]: r for r in _load(os.path.join(wf_dir, "player_reference.json"))["rows"]}
    rounds = [load_round(wf_dir, fz_dir, r) for r in ROUNDS]
    out = []
    for i, rnd in enumerate(rounds):
        for model in MODELS:
            base = None
            for method in METHODS:
                res = evaluate_round(rnd, rounds[:i], reference, model, method)
                if method == "none":
                    base = res
                else:
                    a, b = set(base["squad"]["starters"]), set(res["squad"]["starters"])
                    res["vs_baseline"] = {"starters_in": sorted(b - a), "starters_out": sorted(a - b),
                                          "squad_points_delta": res["squad"]["actual_squad_points"] - base["squad"]["actual_squad_points"],
                                          "formation_changed": res["squad"]["formation"] != base["squad"]["formation"]}
                out.append(res)
    return {"policy": "position_calibration_v1 (research only)", "rounds": list(ROUNDS), "results": out}


def main(argv: list[str]) -> None:
    if len(argv) != 3:
        raise SystemExit(__doc__)
    wf_dir, fz_dir, out_dir = argv
    report = run(wf_dir, fz_dir)
    os.makedirs(out_dir, exist_ok=False)
    with open(os.path.join(out_dir, "position_calibration_study.json"), "x", encoding="utf-8") as f:
        json.dump(report, f, indent=1, sort_keys=True)
    print(f"wrote {len(report['results'])} evaluations")


if __name__ == "__main__":
    main(sys.argv[1:])
