"""Fixed-weight ensemble experiment on season 12, MD1-MD6 (docs/ensemble-experiment.md). Research only.

Nothing in the prediction pipeline, freezes or API imports this module; it runs only when invoked explicitly:

    python -m app.prediction.ensemble_experiment WALK_FORWARD_DIR FREEZES_DIR OUT_DIR

Two pre-registered, non-trained aggregations of already-produced predictions (no weights are fitted, and no
result of any round is read while the aggregated values are built):

* ensemble_equal_v1 - for every player with a valid prediction from all three members
  (gb_v4, gb_v4_two_stage, event_v3): (gb_v4 + gb_v4_two_stage + event_v3) / 3, in expected fantasy points.
* ensemble_consensus_v1 - exploratory. For each member, every player of the evaluated population gets the
  percentile of his prediction across the whole population (average ranks for ties; 1 = highest prediction,
  0 = lowest); the consensus score is the plain mean of the three percentiles. It is dimensionless: it is fed to
  the same optimizer only to see which legal squad a rank-agreement signal selects, never compared with points.

Inputs: MD1-MD4 come from the stored walk-forward reference replays (their provenance metadata is checked: the
simulated prediction time precedes the cutoff, training uses only earlier season-12 matchdays whose last kickoff is
at least 3 h before the cutoff, availability is not captured); MD5-MD6 come from the original freezes, whose
payload SHA-256 is recomputed and must equal both the stored and the expected value. Squads use the unchanged exact
optimizer (120M, two per club, 15 players, seven formations, lexicographic XI > bench > lowest ids) and Sport5
automatic substitutions; no captain or chips.
"""
from __future__ import annotations

import json
import math
import os
import sys
from datetime import datetime, timedelta
from statistics import mean, median
from zoneinfo import ZoneInfo

from app.core.canonical import canonical_sha256

from .metrics import average_ranks, mae, rmse, spearman
from .squad_optimizer import (POSITIONS, Candidate, Outcome, Stage, check_squad, optimize_squad, rules_for_stage,
                              score_squad)

MODELS = ("wa_uefa_v1_1", "gb_v4", "gb_v4_two_stage", "event_v3")
MEMBERS = ("gb_v4", "gb_v4_two_stage", "event_v3")
ROUNDS = (285, 286, 287, 288, 289, 290)
MD = {r: i + 1 for i, r in enumerate(ROUNDS)}
FREEZES = {289: ("freeze_s12_r5_20261124T100643+0200_74c96a09548b.json",
                 "74c96a09548b1c5ea5693c4161d5f24504ac2d3d8dedac5129efff9f567392fc"),
           290: ("freeze_s12_r6_20261208T111514+0200_8666a422fb64.json",
                 "8666a422fb64eec01af8734ecb723f5dda88f7d07b53ba73d635fc050285b01e")}
POS = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}
BUDGET = 120_000_000
VALID = ("official", "reconstructed_validated_rules", "no_appearance")
RESULT_DELAY = timedelta(hours=3)
TZ = ZoneInfo("Asia/Jerusalem")


class IntegrityError(Exception):
    pass


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ------------------------------------------------------------------------------------------------------ inputs

def verify_freeze(document: dict, expected_sha: str) -> dict:
    """Return the payload of an original freeze after checking it is byte-for-byte the frozen content."""
    payload = document["payload"]
    actual = canonical_sha256(payload)
    if actual != expected_sha or document.get("payload_sha256") != expected_sha:
        raise IntegrityError(f"freeze payload hash mismatch: {actual}")
    if datetime.fromisoformat(payload["predicted_at"]) >= datetime.fromisoformat(payload["deadline"]["deadline"]):
        raise IntegrityError("freeze predicted at or after the deadline")
    return payload


def verify_replay(replay: dict) -> None:
    """Leakage audit of a stored walk-forward replay from its own provenance metadata."""
    cutoff = datetime.fromisoformat(replay["cutoff_local"]).replace(tzinfo=TZ)
    predicted = datetime.fromisoformat(replay["simulated_prediction_time_local"]).replace(tzinfo=TZ)
    if predicted >= cutoff:
        raise IntegrityError("replay predicted at or after the cutoff")
    training = replay["training"]
    last = datetime.fromisoformat(training["last_training_matchday_kickoff"]).replace(tzinfo=ZoneInfo("UTC"))
    if last + RESULT_DELAY > cutoff:
        raise IntegrityError("replay trained on a matchday finishing after the cutoff")
    current = sorted(r for s, r in training["matchdays"] if s == replay["season_id"])
    if current != list(range(1, replay["round_index"])):
        raise IntegrityError(f"replay trained on season rounds {current} for round index {replay['round_index']}")
    sources = set(replay["population"]["availability_sources"])
    if sources - {"not_captured_before_cutoff"}:
        raise IntegrityError(f"replay used availability sources {sources}")


def load_round(wf_dir: str, fz_dir: str, round_id: int) -> dict:
    if round_id in FREEZES:
        name, sha = FREEZES[round_id]
        models, source = verify_freeze(_load(os.path.join(fz_dir, name)), sha)["models"], "original_freeze"
    else:
        replay = _load(os.path.join(wf_dir, f"r{round_id}_reference_replay_predictions.json"))
        verify_replay(replay)
        models, source = replay["models"], "reference_walk_forward"
    preds = {n: {p["player_id"]: float(p["expected_points"]) for p in models[n]["predictions"]
                 if not p["abstained"] and p["expected_points"] is not None and math.isfinite(p["expected_points"])}
             for n in MODELS}
    versions = {n: models[n].get("version") for n in MODELS}
    results = {int(k): v for k, v in _load(os.path.join(wf_dir, f"r{round_id}_results.json")).items()
               if v["target_quality"] in VALID and v["target_points"] is not None}
    return {"round_id": round_id, "source": source, "predictions": preds, "versions": versions, "results": results}


# -------------------------------------------------------------------------------------------------- aggregations

def covered(preds: dict[str, dict[int, float]], members=MEMBERS) -> set[int]:
    """Players with a valid prediction from every member (no imputation)."""
    return set.intersection(*(set(preds[m]) for m in members))


def equal_ensemble(preds: dict[str, dict[int, float]], members=MEMBERS, population=None) -> dict[int, float]:
    """ensemble_equal_v1: the unweighted mean of the members' expected points. Takes predictions only."""
    ids = covered(preds, members) if population is None else set(population)
    missing = [pid for pid in ids if any(pid not in preds[m] for m in members)]
    if missing:
        raise ValueError(f"{len(missing)} players lack a member prediction")
    return {pid: math.fsum(preds[m][pid] for m in sorted(members)) / len(members) for pid in sorted(ids)}


def percentiles(values: dict[int, float]) -> dict[int, float]:
    """1 for the highest value, 0 for the lowest, average ranks for ties."""
    ids = sorted(values)
    if len(ids) < 2:
        return {pid: 1.0 for pid in ids}
    ranks = average_ranks([values[i] for i in ids])  # 1 = lowest
    return {pid: (r - 1) / (len(ids) - 1) for pid, r in zip(ids, ranks)}


def consensus(preds: dict[str, dict[int, float]], population, members=MEMBERS) -> dict[int, float]:
    """ensemble_consensus_v1: the mean over members of the player's population-wide prediction percentile."""
    ids = sorted(population)
    per = {m: percentiles({pid: preds[m][pid] for pid in ids}) for m in sorted(members)}
    return {pid: math.fsum(per[m][pid] for m in sorted(members)) / len(members) for pid in ids}


# ----------------------------------------------------------------------------------------------------- evaluation

def prediction_metrics(values: dict[int, float], results: dict, ids, position: dict[int, str], points: bool = True) -> dict:
    ids = sorted(ids)
    pv = [values[i] for i in ids]
    av = [results[i]["target_points"] for i in ids]
    order = sorted(ids, key=lambda i: (-values[i], i))[:11]
    best = sum(sorted(av, reverse=True)[:11])
    out = {"n": len(ids), "spearman": spearman(pv, av), "top11_points": sum(results[i]["target_points"] for i in order),
           "top11_best": best}
    out["top11_capture"] = out["top11_points"] / best if best else None
    if points:
        out.update({"mae": mae(pv, av), "rmse": rmse(pv, av), "bias": mean(p - a for p, a in zip(pv, av))})
    out["by_position"] = {}
    for p in POSITIONS:
        g = [i for i in ids if position[i] == p]
        gp, ga = [values[i] for i in g], [results[i]["target_points"] for i in g]
        row = {"n": len(g), "spearman": spearman(gp, ga) if len(g) > 2 else None}
        if points and g:
            row.update({"mae": mae(gp, ga), "bias": mean(x - y for x, y in zip(gp, ga))})
        out["by_position"][p] = row
    return out


def select_squad(values: dict[int, float], ids, reference: dict, results: dict) -> dict:
    ids = sorted(ids)
    cands = {pid: Candidate(pid, POS[reference[pid]["position_code"]], int(reference[pid]["price"]),
                            reference[pid]["team_id"], float(values[pid])) for pid in ids}
    rules = rules_for_stage(Stage.LEAGUE_PHASE, BUDGET)
    squad = optimize_squad(cands.values(), rules)
    problems = check_squad(squad, cands)
    if problems:
        raise IntegrityError(f"illegal squad: {problems}")
    outcomes = {pid: Outcome(bool(results[pid]["appeared"]), results[pid]["target_points"] if results[pid]["appeared"] else None)
                for pid in ids}
    score = score_squad(squad, outcomes)
    if score["captain_multiplier_applied"] or score["chips_applied"]:
        raise IntegrityError("captain or chip applied")
    starters = [pid for p in POSITIONS for pid in squad.starters[p]]
    return {"formation": squad.formation, "starters": starters, "bench": [squad.bench[p] for p in POSITIONS],
            "players": squad.player_ids(), "cost": squad.cost, "remaining_budget": BUDGET - squad.cost,
            "max_per_club": max(squad.club_counts.values()), "legal": True,
            "predicted_starting_xi": squad.predicted_starting_xi, "predicted_bench": squad.predicted_bench,
            "actual_starting_xi": score["actual_starting_xi"], "substitute_points": score["actual_substitute_contribution"],
            "actual": score["actual_bonus_free_squad_points"], "substitutions": score["substitutions"],
            "starter_lines": [{"player_id": pid, "position": cands[pid].position, "value": values[pid],
                               "price": cands[pid].price, "club": cands[pid].club_id,
                               "appeared": bool(results[pid]["appeared"]), "points": results[pid]["target_points"]}
                              for pid in starters]}


def evaluate_round(rnd: dict, reference: dict) -> dict:
    preds, results = rnd["predictions"], rnd["results"]
    usable = lambda ids: sorted(i for i in ids if i in results and i in reference)  # noqa: E731
    populations = {"members3": usable(covered(preds, MEMBERS)), "all4": usable(covered(preds, MODELS))}
    position = {pid: POS[reference[pid]["position_code"]] for pid in populations["members3"]}
    out = {"round_id": rnd["round_id"], "md": MD[rnd["round_id"]], "source": rnd["source"], "versions": rnd["versions"],
           "coverage": {n: len(preds[n]) for n in MODELS} | {k: len(v) for k, v in populations.items()}, "populations": {}}
    for name, ids in populations.items():
        values = {n: {i: preds[n][i] for i in ids} for n in MODELS if all(i in preds[n] for i in ids)}
        values["ensemble_equal_v1"] = equal_ensemble(preds, MEMBERS, ids)
        values["ensemble_consensus_v1"] = consensus(preds, ids)
        block = {"n": len(ids), "metrics": {}, "squads": {}}
        for model, v in values.items():
            block["metrics"][model] = prediction_metrics(v, results, ids, position, points=model != "ensemble_consensus_v1")
            sq = select_squad(v, ids, reference, results)
            for line in sq["starter_lines"]:
                line["members"] = {m: preds[m][line["player_id"]] for m in MODELS if line["player_id"] in preds[m]}
            block["squads"][model] = sq
        out["populations"][name] = block
    return out


COMPARE = ("ensemble_equal_v1", "ensemble_consensus_v1")


def robustness(scores: dict[str, list[int]], challenger: str) -> dict:
    """Paired per-matchday comparison of one challenger against each other model (six rounds: descriptive only)."""
    out = {}
    for base, b in scores.items():
        if base == challenger:
            continue
        d = [x - y for x, y in zip(scores[challenger], b)]
        out[base] = {"diffs": d, "total_diff": sum(d), "wins": sum(x > 0 for x in d), "losses": sum(x < 0 for x in d),
                     "ties": sum(x == 0 for x in d), "median_diff": median(d), "best": max(d), "worst": min(d),
                     "leave_one_out_total_diff": [sum(d) - x for x in d],
                     "md1_4_diff": sum(d[:4]), "md5_6_diff": sum(d[4:])}
    return out


def selection_analysis(rounds: list[dict], population: str = "all4") -> dict:
    """Starter overlap with each model, points of starters gained vs lost, member agreement, DNP and high scorers."""
    out = {}
    for rnd in rounds:
        squads = rnd["populations"][population]["squads"]
        xi = {m: {l["player_id"]: l for l in s["starter_lines"]} for m, s in squads.items()}
        per = {}
        for ch in COMPARE:
            comp = {}
            for base in MODELS:
                gained, lost = set(xi[ch]) - set(xi[base]), set(xi[base]) - set(xi[ch])
                comp[base] = {"shared_starters": len(set(xi[ch]) & set(xi[base])),
                              "shared_squad": len(set(squads[ch]["players"]) & set(squads[base]["players"])),
                              "in": sorted(gained), "out": sorted(lost),
                              "in_points": sum(xi[ch][i]["points"] for i in gained),
                              "out_points": sum(xi[base][i]["points"] for i in lost)}
            agreement = [sum(pid in xi[m] for m in MEMBERS) for pid in xi[ch]]
            per[ch] = {"vs": comp, "member_xi_agreement": {str(k): agreement.count(k) for k in range(4)}}
        per["by_model"] = {m: {"dnp_starters": sum(not l["appeared"] for l in xi[m].values()),
                               "starters_8plus": sum(l["points"] >= 8 for l in xi[m].values()),
                               "starters_10plus": sum(l["points"] >= 10 for l in xi[m].values()),
                               "formation": squads[m]["formation"], "cost": squads[m]["cost"]} for m in squads}
        # How far each equal-ensemble starter's member predictions spread (reliance on one extreme prediction).
        per["equal_member_spread"] = [max(l["members"][m] for m in MEMBERS) - min(l["members"][m] for m in MEMBERS)
                                      for l in xi["ensemble_equal_v1"].values()]
        per["single_member_spread"] = {m: [max(l["members"][k] for k in MEMBERS) - min(l["members"][k] for k in MEMBERS)
                                           for l in xi[m].values()] for m in MEMBERS}
        out[str(rnd["md"])] = per
    return out


def summarize(report: dict) -> dict:
    out = {}
    for population in ("all4", "members3"):
        models = [m for m in report["rounds"][0]["populations"][population]["squads"]]
        scores = {m: [r["populations"][population]["squads"][m]["actual"] for r in report["rounds"]] for m in models}
        out[population] = {"scores": scores, "totals": {m: sum(v) for m, v in scores.items()},
                           "robustness": {ch: robustness(scores, ch) for ch in COMPARE}}
    out["selection"] = selection_analysis(report["rounds"])
    return out


def run(wf_dir: str, fz_dir: str) -> dict:
    reference = {r["player_id"]: r for r in _load(os.path.join(wf_dir, "player_reference.json"))["rows"]}
    rounds = [evaluate_round(load_round(wf_dir, fz_dir, r), reference) for r in ROUNDS]
    return {"policy": "ensemble_equal_v1 + ensemble_consensus_v1 (research only, pre-registered, no fitted weights)",
            "members": list(MEMBERS), "rounds": rounds}


def main(argv: list[str]) -> None:
    if len(argv) != 3:
        raise SystemExit(__doc__)
    wf_dir, fz_dir, out_dir = argv
    report = run(wf_dir, fz_dir)
    os.makedirs(out_dir, exist_ok=False)
    with open(os.path.join(out_dir, "ensemble_experiment.json"), "x", encoding="utf-8") as f:
        json.dump(report, f, indent=1, sort_keys=True)
    with open(os.path.join(out_dir, "ensemble_summary.json"), "x", encoding="utf-8") as f:
        json.dump(summarize(report), f, indent=1, sort_keys=True)
    for r in report["rounds"]:
        print(r["md"], {k: {m: s["actual"] for m, s in b["squads"].items()} for k, b in r["populations"].items()})


if __name__ == "__main__":
    main(sys.argv[1:])
