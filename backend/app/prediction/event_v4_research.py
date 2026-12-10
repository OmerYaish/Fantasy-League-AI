"""Event-Based improvement research (docs/event-based-improvement-research.md). Research only.

Imported by nothing in the application; `event_v3` (event_based.py) is not modified. Command (from backend/):

    python -m app.prediction.event_v4_research [--audit-only] WALK_FORWARD_DIR FREEZES_DIR OUT_DIR

`--audit-only` fits event_v3 alone (the diagnosis on which the correction was decided).

It replays season 12 MD1-MD4 (reference mode) and MD5-MD6 (capture mode: the original freezes' own pre-deadline
snapshot, population and availability), fits the registered event_v3 and the experimental model in the same
replays, checks that event_v3 reproduces the stored/frozen predictions exactly, and writes a component-level audit
(appearance, minutes, goals, assists, clean sheets, goals conceded, cards and penalty events, points by component)
plus legal-squad results from the unchanged exact optimizer.
"""
from __future__ import annotations

import json
import math
import os
import sys
from collections import defaultdict
from dataclasses import replace
from statistics import mean
from typing import Any, Mapping

from app.scoring import rules
from app.services.match_details import goals_from_points

from .ensemble_experiment import FREEZES, MD, POS, ROUNDS, select_squad, verify_freeze
from .event_based import EXPERIMENTS as EVENT_EXPERIMENTS, EventBased
from .feature_audit import realistic_set, variant_metrics
from .interface import TrainingData, freeze

VALID = ("official", "reconstructed_validated_rules", "no_appearance")
CAPTURE_ROUNDS = (289, 290)
EXPERIMENTAL = "event_v4_research"
# Sport5 component name -> event_v3 component name (points)
COMPONENTS = {"MinutesPlayed": "minutes", "Goals": "goals", "Assists": "assists", "CleanGames": "clean_sheet",
              "GoalsAbsorbed": "goals_conceded", "YellowCards": "yellow_cards", "RedCards": "red_cards",
              "OwnGoals": "own_goals", "PenaltiesMissed": "penalties_missed", "CausedPenalty": "penalties_caused",
              "FailedForPenalty": "penalties_won", "PenaltiesStopped": "penalties_saved"}


# ------------------------------------------------------------------------------------- experimental model

VERIFIED_SCORING_SEASONS = frozenset({12})
RECOVERED_QUALITY = "validated_season_position_components"


def recovered_goal_table(stats: list[dict], verified_seasons=VERIFIED_SCORING_SEASONS) -> dict[tuple, int]:
    """(season, fixture, player) -> goals, recovered from the Sport5 goal points with the appearance's own position.

    Only for seasons whose scoring is verified (season 12: reconstructed points match the official points with the
    recorded same-season position), only for non-rejected reconstructed appearances with a position, and only when
    the inversion is exact (rules.GOAL_POINTS; brace/hat-trick bonus included). Nothing else is inferred.
    """
    out = {}
    for a in stats:
        if (a.get("season_id") not in verified_seasons or a.get("source") != "reconstructed"
                or a.get("appearance_status") == "rejected" or a.get("position_code") is None):
            continue
        goals = goals_from_points((a.get("components") or {}).get("Goals"), a["position_code"])
        if goals is not None:
            out[(a["season_id"], a["fixture_id"], a["player_id"])] = goals
    return out


def with_recovered_goals(appearances, table: Mapping[tuple, int]) -> tuple[list[dict], dict]:
    """Fill `events.goals` only where event_v3's history left it unknown for lack of a raw stream."""
    out, counts = [], {"recovered": 0, "recovered_positive": 0, "unchanged": 0, "still_unknown": 0}
    for a in appearances:
        e = a.get("events") or {}
        key = (a["season_id"], a["fixture_id"], a["player_id"])
        if e.get("goals") is None and e.get("goals_quality") == "position_independent_components_only" and key in table:
            out.append({**a, "events": {**e, "goals": table[key], "goals_quality": RECOVERED_QUALITY}})
            counts["recovered"] += 1
            counts["recovered_positive"] += table[key] > 0
        else:
            out.append(a)
            counts["unchanged" if e.get("goals") is not None else "still_unknown"] += 1
    return out, counts


class EventRecoveredGoals(EventBased):
    """event_v4_research: event_v3 with season-12 goal history restored (one data-processing correction).

    Defect (docs/event-based-improvement-research.md section 5): no season-12 fixture has a raw event stream, so
    event_v3 reads season-12 goals from the Sport5 goal points with the position deliberately withheld. Zero goal
    points invert to 0 without a position, but any positive value cannot, so every scoring appearance gets
    goals=None and is dropped from goal-rate estimation while every non-scoring appearance counts as 0 goals.
    Goal rates (player and prior) are therefore censored on the outcome.

    Correction: for seasons with verified scoring, invert the goal points with the appearance's own recorded
    same-season position (exact, see recovered_goal_table). Everything else - shrinkage, priors, minutes,
    allocation, team strength, scoring conversion, appearance model, abstention - is event_v3 unchanged, and only
    training appearances (all completed before the cutoff) are ever looked up.
    """

    def __init__(self, recovered: Mapping[tuple, int]):
        super().__init__(EVENT_EXPERIMENTS["event_v3"], name=EXPERIMENTAL)
        self.version = f"{self.version}+season_goal_recovery_v1"
        self.recovered = dict(recovered)
        self.recovery_counts: dict = {}

    def fit(self, training: TrainingData) -> None:
        apps, self.recovery_counts = with_recovered_goals(training.appearances, self.recovered)
        super().fit(replace(training, appearances=freeze(apps)))
        self.fit_summary["goal_recovery"] = self.recovery_counts


# ------------------------------------------------------------------------------------------- the audit

def realized_components(stats: list[dict]) -> dict[int, dict]:
    """Per player: summed actual component points and event counts over the round's fixtures."""
    out: dict[int, dict] = {}
    for a in stats:
        if a.get("source") != "reconstructed" or a.get("appearance_status") == "rejected":
            continue
        d = out.setdefault(a["player_id"], {"points": defaultdict(float), "minutes": 0, "goals_conceded": 0, "apps": 0})
        for k, name in COMPONENTS.items():
            d["points"][name] += (a.get("components") or {}).get(k) or 0
        d["minutes"] += a.get("minutes") or 0
        d["goals_conceded"] += a.get("goals_conceded") or 0
        d["apps"] += 1
    return out


def brier(pairs) -> float | None:
    pairs = list(pairs)
    return mean((p - y) ** 2 for p, y in pairs) if pairs else None


def calibration(pairs, edges=(0, 0.05, 0.1, 0.2, 0.3, 0.5, 0.7, 0.9, 1.0001)) -> list[dict]:
    out = []
    for lo, hi in zip(edges, edges[1:]):
        b = [(p, y) for p, y in pairs if lo <= p < hi]
        if b:
            out.append({"bin": [lo, min(hi, 1.0)], "n": len(b), "mean_pred": mean(p for p, _ in b),
                        "observed": mean(y for _, y in b)})
    return out


def poisson_deviance(pairs) -> float | None:
    pairs = [(max(mu, 1e-9), y) for mu, y in pairs]
    if not pairs:
        return None
    return mean(2 * ((y * math.log(y / mu) if y > 0 else 0) - (y - mu)) for mu, y in pairs)


def count_metrics(pairs) -> dict:
    pairs = list(pairs)
    if not pairs:
        return {"n": 0}
    return {"n": len(pairs), "mean_pred": mean(p for p, _ in pairs), "mean_obs": mean(y for _, y in pairs),
            "bias": mean(p - y for p, y in pairs), "mae": mean(abs(p - y) for p, y in pairs),
            "poisson_deviance": poisson_deviance(pairs)}


def component_audit(rows: list[dict]) -> dict:
    """rows: one per (round, player) with the model's explanation, outcome and position."""
    out: dict[str, Any] = {"n": len(rows)}
    out["appearance"] = {"brier": brier((r["p"], r["appeared"]) for r in rows),
                         "mean_pred": mean(r["p"] for r in rows), "observed": mean(r["appeared"] for r in rows),
                         "calibration": calibration([(r["p"], r["appeared"]) for r in rows])}
    out["minutes_all"] = count_metrics((r["exp_minutes"], r["minutes"]) for r in rows)
    out["minutes_participants"] = count_metrics((r["min_given_app"], r["minutes"]) for r in rows if r["appeared"])
    out["goals"] = count_metrics((r["exp_goals"], r["goals"]) for r in rows)
    out["assists"] = count_metrics((r["exp_assists"], r["assists"]) for r in rows)
    out["scorer_probability"] = {"brier": brier((r["p_score"], r["goals"] > 0) for r in rows),
                                 "calibration": calibration([(r["p_score"], r["goals"] > 0) for r in rows])}
    out["clean_sheet_60"] = {"brier": brier((r["p_cs"], r["clean_sheet"]) for r in rows),
                             "mean_pred": mean(r["p_cs"] for r in rows), "observed": mean(r["clean_sheet"] for r in rows),
                             "calibration": calibration([(r["p_cs"], r["clean_sheet"]) for r in rows])}
    out["goals_conceded_on_pitch"] = count_metrics((r["exp_conceded"], r["conceded"]) for r in rows)
    comp = sorted({c for r in rows for c in (*r["pred_points"], *r["real_points"])})
    out["points_by_component"] = {c: {"mean_pred": mean(r["pred_points"].get(c, 0) for r in rows),
                                      "mean_real": mean(r["real_points"].get(c, 0) for r in rows),
                                      "bias": mean(r["pred_points"].get(c, 0) - r["real_points"].get(c, 0) for r in rows)}
                                  for c in comp}
    # Error decomposition with cross terms: total squared error = sum_c sum_d E[e_c e_d].
    err = {c: [r["pred_points"].get(c, 0) - r["real_points"].get(c, 0) for r in rows] for c in comp}
    n = len(rows)
    cov = {c: {d: sum(x * y for x, y in zip(err[c], err[d])) / n for d in comp} for c in comp}
    total = sum(cov[c][d] for c in comp for d in comp)
    out["squared_error_decomposition"] = {
        "total_mse_of_component_sum": total,
        "own_terms": {c: cov[c][c] for c in comp},
        "cross_terms_total": total - sum(cov[c][c] for c in comp),
        "largest_cross_terms": sorted(((f"{c}|{d}", 2 * cov[c][d]) for i, c in enumerate(comp) for d in comp[i + 1:]),
                                      key=lambda kv: -abs(kv[1]))[:6]}
    out["conversion_check"] = {"mean_abs(sum real components - target)": mean(abs(sum(r["real_points"].values()) - r["target"]) for r in rows),
                               "mismatches": sum(abs(sum(r["real_points"].values()) - r["target"]) > 1e-9 for r in rows)}
    return out


def audit_rows(model: EventBased, ids, results, stats_by_player, positions, round_id) -> list[dict]:
    out = []
    explanations = model.predict_events()
    keys = {k[2]: k for k in explanations}
    for pid in ids:
        e = explanations[keys[pid]]
        res = results[pid]
        st = stats_by_player.get(pid)
        appeared = bool(res["appeared"])
        q = e["fixture_appearance_probability"] or 0
        dists = e["minutes_distribution"]
        # P(score >= 1) under event_v3's own Poisson assumption, summed over fixtures (one in the league phase).
        p_score = 0.0
        for f in e["fixtures"]:
            if f["minutes"] > 0 and q > 0:
                rate = f["goals"] / f["minutes"]  # per-minute goal rate in this fixture
                p_score = 1 - (1 - p_score) * (1 - q * sum(w * (1 - math.exp(-rate * m)) for m, w in dists.items()))
        out.append({
            "round_id": round_id, "player_id": pid, "position": positions[pid], "appeared": appeared,
            "p": e["appearance_probability"], "exp_minutes": e["minutes"],
            "min_given_app": e["matchday_minutes_given_appearance"], "minutes": st["minutes"] if st else 0,
            "exp_goals": e["goals"], "exp_assists": e["assists"], "p_score": p_score,
            "p_cs": e["clean_sheet_60_probability"], "exp_conceded": e["goals_conceded"],
            "goals": res.get("goals") or 0, "assists": res.get("assists") or 0,
            "clean_sheet": bool(res.get("clean_sheet_60")), "conceded": st["goals_conceded"] if st else 0,
            "pred_points": {k: v for k, v in e["components"].items()},
            "real_points": dict(st["points"]) if st else {}, "target": res["target_points"],
            "history_appearances": e["history_appearances"], "population_basis": e["population_basis"],
            "expected_points": e["expected_points"],
        })
    return out


def summarize_audit(rows: list[dict], realistic_keys: set) -> dict:
    groups = {"all": rows, "realistic": [r for r in rows if (r["round_id"], r["player_id"]) in realistic_keys]}
    for p in ("GK", "DEF", "MID", "FWD"):
        groups[f"position_{p}"] = [r for r in rows if r["position"] == p]
        groups[f"realistic_{p}"] = [r for r in groups["realistic"] if r["position"] == p]
    groups["history_lt_5_apps"] = [r for r in rows if r["history_appearances"] < 5]
    groups["history_ge_5_apps"] = [r for r in rows if r["history_appearances"] >= 5]
    return {g: component_audit(v) for g, v in groups.items() if v}


# ------------------------------------------------------------------------------------------- squads

def robustness(scores: dict[str, list[int]], baseline: str) -> dict:
    out = {}
    base = scores[baseline]
    for name, vals in scores.items():
        diffs = [v - b for v, b in zip(vals, base)]
        out[name] = {"per_round": vals, "diff": diffs, "md1_4": sum(vals[:4]), "md5_6": sum(vals[4:]), "md1_6": sum(vals),
                     "rounds_better": sum(d > 0 for d in diffs), "rounds_worse": sum(d < 0 for d in diffs),
                     "leave_one_round_out_diff": {f"MD{i + 1}": sum(diffs) - d for i, d in enumerate(diffs)},
                     "largest_single_round_share": (max(diffs) / sum(diffs)) if sum(diffs) > 0 else None}
    return out


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


async def run(wf_dir: str, fz_dir: str, log=print, experimental: bool = True) -> dict:
    from app.core.config import settings
    from app.core.database import create_client
    from app.repositories.fantasy import FantasyRepository
    from . import walk_forward as wf
    from .registry import MODELS

    db = create_client(settings)[settings.mongodb_database]
    repo = FantasyRepository(db)
    reference = await wf.load_season_reference(repo, 12)
    inputs = await wf.load_replay_inputs(repo)
    ref_rows = {r["player_id"]: r for r in _load(os.path.join(wf_dir, "player_reference.json"))["rows"]}
    captured = {}

    def keep(name, make):
        def build():
            model = make()
            captured[name] = model
            return model
        return build

    names = ["event_v3", EXPERIMENTAL] if experimental else ["event_v3"]
    saved = {k: MODELS.get(k) for k in names}
    out = {"rounds": [], "audit_rows": {}}
    all_rows = {n: [] for n in names}
    realistic_keys = set()
    try:
        MODELS["event_v3"] = keep("event_v3", saved["event_v3"])
        if experimental:
            recovered = recovered_goal_table([a async for a in db.player_match_stats.find(
                {"season_id": {"$in": sorted(VERIFIED_SCORING_SEASONS)}}, {"_id": 0})])
            MODELS[EXPERIMENTAL] = keep(EXPERIMENTAL, lambda: EventRecoveredGoals(recovered))
            out["recovered_goal_table"] = {"entries": len(recovered), "positive": sum(v > 0 for v in recovered.values())}
        for rid in ROUNDS:
            captured.clear()
            if rid in CAPTURE_ROUNDS:
                fname, sha = FREEZES[rid]
                payload = verify_freeze(_load(os.path.join(fz_dir, fname)), sha)
                rep = await wf.replay_round(repo, inputs, 12, rid, names, frozen_snapshot=payload["snapshot"],
                                            frozen_population=[r["player_id"] for r in payload["population"]["eligible_rows"]])
                source = payload["models"]
            else:
                rep = await wf.replay_round(repo, inputs, 12, rid, names, reference=reference)
                source = _load(os.path.join(wf_dir, f"r{rid}_reference_replay_predictions.json"))["models"]
            rep.pop("_targets")
            stored = {m: {p["player_id"]: p["expected_points"] for p in source[m]["predictions"]
                          if not p["abstained"] and p["expected_points"] is not None} for m in ("gb_v4", "gb_v4_two_stage", "event_v3")}
            preds = {m: {p["player_id"]: p["expected_points"] for p in rep["models"][m]["predictions"]
                         if not p["abstained"] and p["expected_points"] is not None} for m in names}
            reproduced = preds["event_v3"] == stored["event_v3"]
            if not reproduced:
                raise ValueError(f"event_v3 does not reproduce round {rid}")
            results_file = {int(k): v for k, v in _load(os.path.join(wf_dir, f"r{rid}_results.json")).items()
                            if v["target_quality"] in VALID and v["target_points"] is not None}
            targets = {t["player_id"]: t async for t in db.prediction_targets.find(
                {"dataset_version": "pd_v1", "season_id": 12, "round_id": rid}, {"_id": 0})}
            results = {i: {**results_file[i], **{k: targets.get(i, {}).get(k) for k in ("goals", "assists", "clean_sheet_60")}}
                       for i in results_file}
            stats = [a async for a in db.player_match_stats.find({"season_id": 12, "round_id": rid}, {"_id": 0})]
            by_player = realized_components(stats)
            ids = sorted(set(stored["gb_v4"]) & set(stored["gb_v4_two_stage"]) & set(preds["event_v3"]) & set(results) & set(ref_rows))
            pos = {i: POS[ref_rows[i]["position_code"]] for i in ids}
            realistic = realistic_set({**{m: stored[m] for m in ("gb_v4", "gb_v4_two_stage")}, "event_v3": preds["event_v3"]},
                                      ids, pos, models=("gb_v4", "gb_v4_two_stage", "event_v3"))
            realistic_keys |= {(rid, i) for i in realistic}
            block = {"round_id": rid, "md": MD[rid], "mode": rep["mode"], "event_v3_reproduced": reproduced,
                     "population": len(ids), "realistic": len(realistic), "metrics": {}, "squads": {}, "fit": {},
                     "coverage": {m: sum(i in preds[m] for i in ids) for m in names}}
            for m in names:
                block["fit"][m] = {k: v for k, v in captured[m].fit_summary.items()
                                   if k in ("event_appearances", "point_in_time_position_appearances", "goal_recovery", "scorer_fraction",
                                            "assist_fraction", "home_goals", "away_goals")}
                block["fit"][m]["population_basis"] = {str(k): v for k, v in captured[m].population_basis.items()}
                block["fit"][m]["goal_rate_prior_per_90"] = {str(k[0]): (v * 90 if v is not None else None)
                                                             for k, v in captured[m].rate_priors.items() if k[1] == "goals"}
                block["fit"][m]["assist_rate_prior_per_90"] = {str(k[0]): (v * 90 if v is not None else None)
                                                               for k, v in captured[m].rate_priors.items() if k[1] == "assists"}
                if not all(i in preds[m] for i in ids):
                    continue
                vals = {i: preds[m][i] for i in ids}
                block["metrics"][m] = variant_metrics(vals, ids, results, pos, realistic)
                sq = select_squad(vals, ids, ref_rows, results)
                starters = sq["starters"]
                block["squads"][m] = {k: sq[k] for k in ("formation", "starters", "bench", "players", "cost", "max_per_club",
                                                       "predicted_starting_xi", "actual_starting_xi", "substitute_points",
                                                       "actual", "substitutions")}
                block["squads"][m].update(
                    legal_15=len(sq["players"]) == 15 and sq["legal"], n_substitutions=len(sq["substitutions"] or []),
                    high_scorers_selected=sum(results[i]["target_points"] >= 10 for i in sq["players"]),
                    nonappearing_starters=sum(not results[i]["appeared"] for i in starters))
                rows = audit_rows(captured[m], ids, results, by_player, pos, rid)
                all_rows[m].extend(rows)
            if "event_v3" in block["squads"] and EXPERIMENTAL in block["squads"]:
                a, b = block["squads"]["event_v3"], block["squads"][EXPERIMENTAL]
                b["changed_vs_event_v3"] = {"out": sorted(set(a["players"]) - set(b["players"])),
                                            "in": sorted(set(b["players"]) - set(a["players"]))}
                b["formation_changed"] = a["formation"] != b["formation"]
            log(f"MD{MD[rid]} {rep['mode']} reproduced={reproduced} n={len(ids)} " +
                " ".join(f"{m}={block['squads'][m]['actual'] if m in block['squads'] else 'n/a'}" for m in names))
            out["rounds"].append(block)
    finally:
        for k, v in saved.items():
            if v is None:
                MODELS.pop(k, None)
            else:
                MODELS[k] = v
    out["audit"] = {m: summarize_audit(all_rows[m], realistic_keys) for m in names}
    out["audit_rows"] = {m: [{k: v for k, v in r.items()} for r in all_rows[m]] for m in names}
    scores = {m: [next(r["squads"][m]["actual"] for r in out["rounds"] if r["round_id"] == rid) for rid in ROUNDS]
              for m in names}
    out["robustness"] = robustness(scores, "event_v3")
    out["experimental_included"] = experimental
    return out


def main(argv: list[str]) -> None:
    import asyncio
    audit_only = argv[:1] == ["--audit-only"]
    argv = argv[1:] if audit_only else argv
    if len(argv) != 3:
        raise SystemExit(__doc__)
    wf_dir, fz_dir, out_dir = argv
    report = asyncio.run(run(wf_dir, fz_dir, log=lambda m: print(m, flush=True), experimental=not audit_only))
    os.makedirs(out_dir, exist_ok=True)
    name = "event_v3_audit.json" if audit_only else "event_v4_research.json"
    with open(os.path.join(out_dir, name), "x", encoding="utf-8") as f:
        json.dump(report, f, indent=1, sort_keys=True, default=str)
    print("wrote", name)


if __name__ == "__main__":
    main(sys.argv[1:])
