"""Final historical feature-correction evaluation (docs/final-historical-feature-evaluation.md). Research only.

Imported by nothing in the application. One explicitly invoked command (from backend/):

    python -m app.prediction.final_feature_evaluation WALK_FORWARD_DIR FREEZES_DIR OUT_DIR

Pre-registered 2x2 design per GB base model (gb_v4, gb_v4_two_stage), fixed before any run; nothing is tuned:

    label policy   L0 = registered labels             L1 = historical_labels_v1 (feature_audit; assumes the
                                                            2026/27 pool position for past seasons: sensitivity)
    feature policy F0 = registered features           F1 = verified_points_features_v1 (below)

L0F0 is the registered model itself (MODELS[base]) and must reproduce the stored predictions exactly.

verified_points_features_v1: every fantasy-points-derived history feature is set to missing when the season it is
computed from has unverified scoring (seasons 2, 5, 8: points known only for appearances without a goal or clean
sheet, i.e. censored on the outcome). Season-12 current-season points features are exact and kept. Position-free
history (minutes, appearances, starts, goals, assists, clean sheets, team/opponent rates) is untouched. Nothing is
imputed, no historical position or point is created, and the same masking applies to training and prediction rows.

Evaluation: season 12 MD1-MD4 as reference-mode walk-forward replays; MD5-MD6 as capture-mode replays from the
original freezes' own pre-deadline snapshot and population (which reproduce the freezes exactly). Every variant
result is retrospective. Squads use the unchanged exact optimizer (ensemble_experiment.select_squad).
"""
from __future__ import annotations

import json
import math
import os
import sys
from collections import Counter
from statistics import mean
from typing import Any, Mapping, Sequence

from .ensemble_experiment import BUDGET, FREEZES, MD, POS, ROUNDS, select_squad, verify_freeze
from .feature_audit import label_distribution, realistic_set, relabel, variant_metrics
from .gradient_boosting import EXPERIMENTS as GB_EXPERIMENTS, GradientBoosting
from .interface import RowKey, TrainingData, freeze

BASES = ("gb_v4", "gb_v4_two_stage")
LABEL_POLICIES = (None, "historical_labels_v1")
FEATURE_POLICIES = (None, "verified_points_features_v1")
VERIFIED_SCORING_SEASONS = frozenset({12})
VALID = ("official", "reconstructed_validated_rules", "no_appearance")
CURRENT_POINTS_FIELDS = ("points_known_sum", "points_known_apps", "points_avg_known", "points_coverage",
                         "form_last3_points_avg", "form_last3_points_complete")
PREVIOUS_POINTS_FIELDS = ("prev_points_known_sum", "prev_points_known_apps", "prev_points_avg_known",
                          "prev_points_coverage")
REFERENCE_ROUNDS = (285, 286, 287, 288)
CAPTURE_ROUNDS = (289, 290)


def variant_name(base: str, label: str | None, feature: str | None) -> str:
    return "__".join([base, *(p for p in (label, feature) if p)])


VARIANTS = {variant_name(b, lp, fp): (b, lp, fp) for b in BASES for lp in LABEL_POLICIES for fp in FEATURE_POLICIES
            if lp or fp}


def mask_points_features(row: Mapping[str, Any], verified=VERIFIED_SCORING_SEASONS) -> dict:
    """verified_points_features_v1 for one feature row (a new dict; the input is not changed)."""
    out = dict(row)
    season = row["season_id"]
    if season not in verified:
        for f in CURRENT_POINTS_FIELDS:
            out[f] = None
    if row.get("prev_season_id") not in verified:  # season 12's previous season is 8 (unverified scoring)
        for f in PREVIOUS_POINTS_FIELDS:
            out[f] = None
    return out


def check_verified_seasons(training: TrainingData) -> None:
    """The fixed verified-season set must agree with the targets' own scoring flags."""
    for t in training.targets:
        if bool(t.get("scoring_rules_verified")) != (t["season_id"] in VERIFIED_SCORING_SEASONS):
            raise ValueError(f"season {t['season_id']} scoring verification disagrees with the feature policy")


class ResearchGB(GradientBoosting):
    """A registered GB configuration with an optional label policy and/or feature policy. Same hyperparameters."""

    def __init__(self, base: str, label_policy: str | None = None, feature_policy: str | None = None):
        if label_policy not in LABEL_POLICIES or feature_policy not in FEATURE_POLICIES:
            raise ValueError("unknown policy")
        super().__init__(GB_EXPERIMENTS[base], name=variant_name(base, label_policy, feature_policy))
        self.base, self.policy, self.feature_policy = base, label_policy, feature_policy
        self.version = "+".join([self.version, *(p for p in (label_policy, feature_policy) if p)])
        self.relabel_counts: dict = {}

    def _rows(self, rows):
        return [mask_points_features(r) for r in rows] if self.feature_policy else rows

    def fit(self, training: TrainingData) -> None:
        if self.feature_policy:
            check_verified_seasons(training)
            training = TrainingData(cutoff_at=training.cutoff_at, matchdays=training.matchdays,
                                    features=freeze(self._rows(training.features)), targets=training.targets,
                                    fixtures=training.fixtures, appearances=training.appearances)
        if self.policy:
            training, self.relabel_counts = relabel(training, self.policy)
        super().fit(training)
        self.fit_summary.update(label_policy=self.policy, feature_policy=self.feature_policy,
                                relabel_counts=self.relabel_counts)

    def predict(self, rows: Sequence[Mapping[str, Any]]) -> dict[RowKey, float | None]:
        return super().predict(freeze(self._rows(rows)))

    def predict_appearance(self, rows: Sequence[Mapping[str, Any]]) -> dict[RowKey, float | None]:
        return super().predict_appearance(freeze(self._rows(rows)))


# ------------------------------------------------------------------------------------------------- evaluation

def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def squad_block(sq: dict, baseline: dict | None) -> dict:
    out = {k: sq[k] for k in ("formation", "starters", "bench", "players", "cost", "remaining_budget", "max_per_club",
                              "predicted_starting_xi", "predicted_bench", "actual_starting_xi", "substitute_points",
                              "substitutions", "actual")}
    out["legal_15"] = len(sq["players"]) == 15 and sq["cost"] <= BUDGET and sq["legal"]
    out["n_substitutions"] = len(sq["substitutions"] or [])
    if baseline is not None:
        old, new = set(baseline["players"]), set(sq["players"])
        out["changed_vs_baseline"] = {"out": sorted(old - new), "in": sorted(new - old)}
        out["formation_changed"] = baseline["formation"] != sq["formation"]
    return out


def robustness(scores: dict[str, list[int | None]], baselines: dict[str, str]) -> dict:
    """Descriptive only: per-round wins vs the baseline, block totals, leave-one-round-out totals."""
    out = {}
    for name, vals in scores.items():
        base = scores[baselines[name]]
        pairs = [(v, b) for v, b in zip(vals, base) if v is not None]
        diffs = [v - b for v, b in pairs]
        idx = [i for i, v in enumerate(vals) if v is not None]
        block = lambda rs: sum(vals[i] for i in rs if vals[i] is not None)  # noqa: E731
        out[name] = {
            "per_round": vals, "diff_vs_baseline": [v - b if v is not None else None for v, b in zip(vals, base)],
            "md1_4": block(range(4)), "md5_6": block(range(4, 6)), "md1_6": block(range(6)),
            "rounds_better": sum(d > 0 for d in diffs), "rounds_worse": sum(d < 0 for d in diffs),
            "total_diff": sum(diffs),
            "largest_single_round_share_of_gain": (max(diffs) / sum(diffs) if diffs and sum(diffs) > 0 else None),
            "leave_one_round_out_diff": {f"MD{i + 1}": sum(diffs) - (vals[i] - base[i]) for i in idx},
        }
    return out


async def run(wf_dir: str, fz_dir: str, log=print) -> dict:
    from app.core.config import settings
    from app.core.database import create_client
    from app.repositories.fantasy import FantasyRepository
    from . import walk_forward as wf
    from .registry import MODELS

    repo = FantasyRepository(create_client(settings)[settings.mongodb_database])
    reference = await wf.load_season_reference(repo, 12)
    inputs = await wf.load_replay_inputs(repo)
    ref_rows = {r["player_id"]: r for r in _load(os.path.join(wf_dir, "player_reference.json"))["rows"]}
    captured, trainings = {}, {}

    def factory(name, make):
        def build():
            model = make()
            fit = model.fit

            def fit_and_keep(training):
                trainings[name] = training
                fit(training)
            model.fit = fit_and_keep
            captured[name] = model
            return model
        return build

    makers = {**{b: MODELS[b] for b in BASES}, "event_v3": MODELS["event_v3"],
              **{v: (lambda b, lp, fp: (lambda: ResearchGB(b, lp, fp)))(*cfg) for v, cfg in VARIANTS.items()}}
    names = list(makers)
    saved = {k: MODELS.get(k) for k in makers}
    out = {"design": {"bases": BASES, "label_policies": LABEL_POLICIES, "feature_policies": FEATURE_POLICIES,
                      "variants": {k: list(v) for k, v in VARIANTS.items()}}, "rounds": []}
    try:
        for k, make in makers.items():  # in-process only; the registry module is not changed
            MODELS[k] = factory(k, make)
        for rid in ROUNDS:
            captured.clear()
            trainings.clear()
            if rid in CAPTURE_ROUNDS:
                fname, sha = FREEZES[rid]
                payload = verify_freeze(_load(os.path.join(fz_dir, fname)), sha)
                rep = await wf.replay_round(repo, inputs, 12, rid, names, frozen_snapshot=payload["snapshot"],
                                            frozen_population=[r["player_id"] for r in payload["population"]["eligible_rows"]])
                original = {m: {p["player_id"]: p["expected_points"] for p in payload["models"][m]["predictions"]}
                            for m in (*BASES, "event_v3")}
                prices = {r["player_id"]: r.get("price") for r in payload["population"]["eligible_rows"]}
            else:
                rep = await wf.replay_round(repo, inputs, 12, rid, names, reference=reference)
                stored = _load(os.path.join(wf_dir, f"r{rid}_reference_replay_predictions.json"))["models"]
                original = {m: {p["player_id"]: p["expected_points"] for p in stored[m]["predictions"]}
                            for m in (*BASES, "event_v3")}
                prices = None
            rep.pop("_targets")
            preds = {m: {p["player_id"]: p["expected_points"] for p in rep["models"][m]["predictions"]
                         if not p["abstained"] and p["expected_points"] is not None} for m in names}
            reproduced = {m: all(preds[m].get(i) == v for i, v in original[m].items() if v is not None)
                          and set(preds[m]) == {i for i, v in original[m].items() if v is not None}
                          for m in original}
            results = {int(k): v for k, v in _load(os.path.join(wf_dir, f"r{rid}_results.json")).items()
                       if v["target_quality"] in VALID and v["target_points"] is not None}
            ids = sorted(set.intersection(*(set(preds[m]) for m in (*BASES, "event_v3"))) & set(results) & set(ref_rows))
            if prices is not None and any(prices.get(i) not in (None, ref_rows[i]["price"]) for i in ids):
                raise ValueError("freeze prices differ from the reference prices")
            pos = {i: POS[ref_rows[i]["position_code"]] for i in ids}
            realistic = realistic_set({m: preds[m] for m in (*BASES, "event_v3")}, ids, pos, models=(*BASES, "event_v3"))
            block = {"round_id": rid, "md": MD[rid], "mode": rep["mode"],
                     "evaluation": ("capture_replay_of_original_freeze_inputs" if rid in CAPTURE_ROUNDS
                                    else "reference_walk_forward_replay"),
                     "baseline_reproduced": reproduced, "population": len(ids), "realistic": len(realistic),
                     "fit": {}, "training_labels": {}, "metrics": {}, "squads": {}, "coverage": {}}
            for m in names:
                covered = all(i in preds[m] for i in ids)
                block["coverage"][m] = {"predicted": len(preds[m]), "covers_population": covered}
                if m != "event_v3":
                    fs = captured[m].fit_summary or {}
                    block["fit"][m] = {k: fs.get(k) for k in (
                        "training_rows", "training_target_groups", "excluded_training", "active_feature_names",
                        "dropped_no_variation_features", "relabel_counts", "iterations", "fit_kind",
                        "appearance_training_rows", "label_policy", "feature_policy")}
                    block["training_labels"][m] = label_distribution(trainings[m], captured[m])
                if not covered:
                    continue
                vals = {i: preds[m][i] for i in ids}
                block["metrics"][m] = variant_metrics(vals, ids, results, pos, realistic)
                base = VARIANTS.get(m, (m,))[0] if m != "event_v3" else None
                sq = select_squad(vals, ids, ref_rows, results)
                block["squads"][m] = squad_block(sq, block["squads"].get(base) if base and base != m else None)
            log(f"MD{MD[rid]} {rep['mode']} reproduced={reproduced} n={len(ids)} " +
                " ".join(f"{m}={block['squads'][m]['actual'] if m in block['squads'] else 'n/a'}" for m in names))
            out["rounds"].append(block)
    finally:
        for k, v in saved.items():
            if v is None:
                MODELS.pop(k, None)
            else:
                MODELS[k] = v
    scores = {m: [next((r["squads"][m]["actual"] for r in out["rounds"] if r["round_id"] == rid and m in r["squads"]), None)
                  for rid in ROUNDS] for m in names}
    baselines = {m: (VARIANTS[m][0] if m in VARIANTS else m) for m in names}
    out["robustness"] = robustness(scores, baselines)
    return out


def main(argv: list[str]) -> None:
    import asyncio
    if len(argv) != 3:
        raise SystemExit(__doc__)
    wf_dir, fz_dir, out_dir = argv
    report = asyncio.run(run(wf_dir, fz_dir, log=lambda m: print(m, flush=True)))
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "final_feature_evaluation.json"), "x", encoding="utf-8") as f:
        json.dump(report, f, indent=1, sort_keys=True, default=str)
    print("wrote final_feature_evaluation.json")


if __name__ == "__main__":
    main(sys.argv[1:])
