"""Shared feature-quality and data-pipeline audit (docs/shared-feature-quality-audit.md). Research only.

Imported by nothing in the application. Two explicitly invoked commands (from backend/):

    python -m app.prediction.feature_audit audit WALK_FORWARD_DIR FREEZES_DIR OUT_DIR
        read-only MongoDB diagnostics (inventory, missingness, data quality, chronology) and the shared-error
        analysis of the stored MD1-MD4 walk-forward predictions and MD5/MD6 original freezes
    python -m app.prediction.feature_audit labels WALK_FORWARD_DIR OUT_DIR
        experiment for the confirmed defect: GB v4 / Two-Stage refitted with historical_labels_v1 (below) next to the
        unchanged models in the same walk-forward replays; squads from the unchanged optimizer

historical_labels_v1 (pre-registered, labels only; features, hyperparameters and the appearance model unchanged):
    Past-season fantasy points are only known exactly when they do not depend on the (unknown) historical position,
    i.e. for appearances without a goal or clean sheet; every appearance with a goal or clean sheet is
    `provisional_assumed_position` (scored with the player's current pool position) or `unavailable` (no current
    position). GB v4 trains only on exact labels, so its past-season appearance labels contain no goals and no clean
    sheets at all. The variant changes the regression labels of past-season rows only:
      - players with an assumed (current pool) position: provisional points are used as the label;
      - players without one: all their past-season rows are left out of the regression (their observed labels are
        the censored subset). Appearance labels (`appeared`) are untouched, so the Two-Stage appearance model sees
        exactly the same data. Season-12 labels are unchanged.
"""
from __future__ import annotations

import json
import math
import os
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from statistics import mean, pstdev

from scipy.stats import pearsonr, spearmanr

from .ensemble_experiment import MD, POS, ROUNDS, select_squad
from .gradient_boosting import EXPERIMENTS as GB_EXPERIMENTS, GradientBoosting
from .gradient_features import APPEARANCE_FIELDS, BASE_FIELDS
from .interface import TrainingData, freeze

ADVANCED = ("gb_v4", "gb_v4_two_stage", "event_v3")
VALID = ("official", "reconstructed_validated_rules", "no_appearance")
RELEVANT_K = {"GK": 8, "DEF": 20, "MID": 20, "FWD": 12}
HISTORICAL = (2, 5, 8)
# Pre-registered before any variant was run: C is the primary correction; B (conservative) and C_keep are
# sensitivity variants. No variant has tunable parameters; nothing is selected on MD1-MD6.
POLICIES = ("verified_labels_only_v1", "historical_labels_v1", "historical_labels_v1_keep")
BASES = ("gb_v4", "gb_v4_two_stage")
VARIANTS = {f"{b}__{p}": (b, p) for b in BASES for p in POLICIES}
AUDIT_FIELDS = tuple(dict.fromkeys((
    *BASE_FIELDS, *APPEARANCE_FIELDS, "goals", "assists", "goals_per_90", "assists_per_90", "prev_goals", "prev_assists",
    "prev_goals_per_90", "prev_assists_per_90", "provisional_points_avg", "prev_provisional_points_avg",
    "prev_points_avg_known", "team_weighted_strength", "team_uefa_official_coefficient", "team_uefa_missing_ranking",
    "opp_weighted_strength_mean", "position_code", "position_code_assumed", "price", "injured_status_code",
    "expelled_status_code", "missing_status_code")))


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ------------------------------------------------------------------------------------------ the label policies

def assumed_position_players(training: TrainingData) -> set[int]:
    """Players whose past-season provisional points could be computed (a current-season pool position exists)."""
    out = {a["player_id"] for a in training.appearances if a.get("position_code_assumed") is not None}
    out |= {r["player_id"] for r in training.features if r.get("position_code_assumed") is not None}
    return out


def _drop(t: dict, reason: str) -> dict:
    # target_points None -> target_group "excluded_unavailable": the row leaves the regression only.
    # `appeared` is untouched, so appearance labels (Two-Stage appearance model) are identical.
    return {**t, "target_points": None, "label_policy": reason}


def relabel(training: TrainingData, policy: str) -> tuple[TrainingData, dict]:
    """Apply one label policy to the regression labels of past-season (rules-unverified) targets.

    Season-12 targets (scoring_rules_verified) are never changed by any policy.
    """
    if policy not in POLICIES:
        raise ValueError(f"unknown label policy {policy}")
    assumed = assumed_position_players(training)
    out, counts = [], Counter()
    for t in training.targets:
        if t.get("scoring_rules_verified"):
            out.append(t)
            counts["season12_unchanged"] += 1
        elif policy == "verified_labels_only_v1":
            out.append(_drop(t, f"{policy}:past_season_label_removed"))
            counts["past_season_removed"] += 1
        elif policy == "historical_labels_v1" and t["player_id"] not in assumed:
            out.append(_drop(t, f"{policy}:excluded_no_assumed_position"))
            counts["excluded_no_assumed_position"] += 1
        elif t.get("target_quality") == "provisional_assumed_position" and t.get("provisional_points") is not None:
            out.append({**t, "target_points": t["provisional_points"], "target_quality": "reconstructed_rules_unverified",
                        "label_policy": f"{policy}:provisional_assumed_position"})
            counts["provisional_label_used"] += 1
        else:
            out.append(t)
            counts["unchanged"] += 1
    return replace(training, targets=freeze(out)), dict(counts)


def relabel_historical(training: TrainingData) -> tuple[TrainingData, dict]:
    return relabel(training, "historical_labels_v1")


class LabelPolicyGB(GradientBoosting):
    """GB v4 / Two-Stage refitted under one label policy. Same configuration, features and appearance labels."""

    def __init__(self, base: str, policy: str):
        super().__init__(GB_EXPERIMENTS[base], name=f"{base}__{policy}")
        self.version = f"{self.version}+{policy}"
        self.policy = policy
        self.relabel_counts: dict = {}

    def fit(self, training: TrainingData) -> None:
        relabelled, self.relabel_counts = relabel(training, self.policy)
        super().fit(relabelled)
        self.fit_summary["label_policy"] = self.policy
        self.fit_summary["relabel_counts"] = self.relabel_counts


def label_distribution(training: TrainingData, model) -> dict:
    """Composition of the labels a fitted GB model actually trained on (reconstructed from its own filter)."""
    from .backtest import GROUPS as _G, target_group
    targets = training.targets
    if getattr(model, "policy", None):
        targets, _ = relabel(training, model.policy)
        targets = targets.targets
    feats = {(r["season_id"], r["round_id"], r["player_id"]) for r in training.features}
    used = [t for t in targets if (t["season_id"], t["round_id"], t["player_id"]) in feats and target_group(t) in _G
            and (not model.config.two_stage or t.get("appeared") is True)]
    out = {}
    for name, rows in (("past", [t for t in used if not t.get("scoring_rules_verified")]),
                       ("season12", [t for t in used if t.get("scoring_rules_verified")])):
        app = [t for t in rows if t.get("appeared")]
        out[name] = {"rows": len(rows), "appeared": len(app),
                     "mean_label": mean(t["target_points"] for t in rows) if rows else None,
                     "mean_label_appeared": mean(t["target_points"] for t in app) if app else None,
                     "goal_share_appeared": mean((t.get("goals") or 0) > 0 for t in app) if app else None,
                     "assist_share_appeared": mean((t.get("assists") or 0) > 0 for t in app) if app else None,
                     "clean_sheet_share_appeared": mean(bool(t.get("clean_sheet_60")) for t in app) if app else None,
                     "labels_10plus": sum(t["target_points"] >= 10 for t in rows)}
    return out


# ------------------------------------------------------------------------------------------------ audit helpers

def censoring_summary(targets: list[dict]) -> dict:
    """Composition of past-season appearance labels by quality: what exact labels can and cannot contain."""
    out = {}
    for s in sorted({t["season_id"] for t in targets}):
        rows = [t for t in targets if t["season_id"] == s and t.get("appeared")]
        by = defaultdict(list)
        for t in rows:
            by[t["target_quality"]].append(t)
        out[str(s)] = {q: {"n": len(v), "goal_share": mean((t.get("goals") or 0) > 0 for t in v),
                           "clean_sheet_share": mean(bool(t.get("clean_sheet_60")) for t in v),
                           "mean_minutes": mean(t.get("minutes") or 0 for t in v),
                           "mean_points": mean(t["target_points"] for t in v) if all(t.get("target_points") is not None for t in v) else None,
                           "mean_provisional_points": (mean(t["provisional_points"] for t in v if t.get("provisional_points") is not None)
                                                       if any(t.get("provisional_points") is not None for t in v) else None)}
                       for q, v in sorted(by.items())}
        big = [t for t in rows if (t.get("target_points") if t.get("target_points") is not None else t.get("provisional_points") or 0) >= 10]
        out[str(s)]["appearances_10plus"] = {"n": len(big), "exact_label": sum(t.get("target_points") is not None for t in big)}
    return out


def missingness(rows: list[dict], fields=AUDIT_FIELDS) -> dict:
    n = len(rows)
    return {"n": n, **{f: (sum(r.get(f) is None for r in rows) / n if n else None) for f in fields}}


def quality_checks(features: list[dict], targets: list[dict]) -> dict:
    keys = Counter((r["season_id"], r["round_id"], r["player_id"]) for r in features)
    tkeys = Counter((t["season_id"], t["round_id"], t["player_id"]) for t in targets)
    teams = defaultdict(set)
    for r in features:
        teams[(r["season_id"], r["player_id"])].add(r["team_id"])
    s12 = [t for t in targets if t["season_id"] == 12]
    pos12 = defaultdict(set)
    for r in features:
        if r["season_id"] == 12 and r.get("position_code") is not None:
            pos12[r["player_id"]].add(r["position_code"])
    return {
        "duplicate_feature_keys": sum(c > 1 for c in keys.values()),
        "duplicate_target_keys": sum(c > 1 for c in tkeys.values()),
        "players_with_several_teams_in_a_season": sum(len(v) > 1 for v in teams.values()),
        "team_conflict_rows": sum(bool(r.get("team_conflict")) for r in features),
        "target_quality": {str(s): dict(Counter(t["target_quality"] for t in targets if t["season_id"] == s))
                           for s in sorted({t["season_id"] for t in targets})},
        "appeared_with_zero_points_s12": sum(t["appeared"] and t.get("target_points") == 0 for t in s12),
        "not_appeared_with_nonzero_points": sum((not t["appeared"]) and t.get("target_points") not in (None, 0) for t in targets),
        "appeared_without_feature_row": {str(s): sum(t["appeared"] and not t["in_feature_universe"] for t in targets if t["season_id"] == s)
                                         for s in sorted({t["season_id"] for t in targets})},
        "team_changed_between_feature_and_match": sum(bool(t.get("team_changed")) for t in targets),
        "s12_official_vs_reconstructed": dict(Counter(
            "no_official" if t.get("official_points") is None else "no_reconstruction" if t.get("reconstructed_points") is None
            else "match" if t["official_points"] == t["reconstructed_points"] else "mismatch" for t in s12 if t["appeared"])),
        "s12_players_with_inconsistent_position": sum(len(v) > 1 for v in pos12.values()),
    }


def chronology(features: list[dict], snapshots: list[dict], uefa: list[dict], cutoffs: dict) -> dict:
    out = {}
    for rid, cutoff in sorted(cutoffs.items()):
        rows = [r for r in features if r["season_id"] == 12 and r["round_id"] == rid]
        snaps = [s for s in snapshots if s["round_id"] == rid]
        out[str(rid)] = {
            "cutoff": str(cutoff), "feature_rows": len(rows),
            "source_after_cutoff": sum(r.get("max_source_kickoff") is not None and r["max_source_kickoff"] >= r["cutoff_at"] for r in rows),
            "built_after_cutoff": sum(r.get("built_at") is not None and r["built_at"] >= r["cutoff_at"] for r in rows),
            "position_source": dict(Counter(r.get("position_source") for r in rows)),
            "availability_source": dict(Counter(r.get("availability_source") for r in rows)),
            "team_source": dict(Counter(r.get("team_source") for r in rows)),
            "uefa_point_in_time": dict(Counter(str(r.get("team_uefa_point_in_time")) for r in rows)),
            "pool_snapshot_rows": len(snaps),
            "pool_snapshot_rows_before_cutoff": sum(s.get("first_synced_at") is not None and s["first_synced_at"] < cutoff for s in snaps),
        }
    out["uefa_retrieved_at"] = dict(Counter(f"{d.get('sport5_season_id')}:{str(d.get('retrieved_at'))[:10]}" for d in uefa))
    return out


# ------------------------------------------------------------------------------------------ shared error analysis

def load_predictions(wf_dir: str, fz_dir: str, round_id: int) -> tuple[dict, str]:
    from .ensemble_experiment import FREEZES, verify_freeze
    if round_id in FREEZES:
        name, sha = FREEZES[round_id]
        models, source = verify_freeze(_load(os.path.join(fz_dir, name)), sha)["models"], "original_freeze"
    else:
        models, source = _load(os.path.join(wf_dir, f"r{round_id}_reference_replay_predictions.json"))["models"], "reference_walk_forward"
    preds = {m: {p["player_id"]: p for p in models[m]["predictions"]
                 if not p["abstained"] and p["expected_points"] is not None and math.isfinite(p["expected_points"])}
             for m in models}
    return preds, source


def shared_errors(wf_dir: str, fz_dir: str, features: dict) -> dict:
    """Error structure of the three advanced models on the three-model common population (Population B)."""
    reference = {r["player_id"]: r for r in _load(os.path.join(wf_dir, "player_reference.json"))["rows"]}
    per_round, recurring_over, recurring_under, club_resid = [], Counter(), Counter(), defaultdict(list)
    seg_rows = []
    for rid in ROUNDS:
        preds, source = load_predictions(wf_dir, fz_dir, rid)
        results = {int(k): v for k, v in _load(os.path.join(wf_dir, f"r{rid}_results.json")).items()
                   if v["target_quality"] in VALID and v["target_points"] is not None}
        ids = sorted(set.intersection(*(set(preds[m]) for m in ADVANCED)) & set(results) & set(reference))
        pos = {i: POS[reference[i]["position_code"]] for i in ids}
        actual = {i: results[i]["target_points"] for i in ids}
        err = {m: {i: preds[m][i]["expected_points"] - actual[i] for i in ids} for m in ADVANCED}
        realistic = set()
        for m in ADVANCED:
            for p, k in RELEVANT_K.items():
                realistic |= set(sorted((i for i in ids if pos[i] == p), key=lambda i: (-preds[m][i]["expected_points"], i))[:k])
        corr = {}
        for a, b in (("gb_v4", "gb_v4_two_stage"), ("gb_v4", "event_v3"), ("gb_v4_two_stage", "event_v3")):
            for name, group in (("all", ids), ("realistic", sorted(realistic))):
                x, y = [err[a][i] for i in group], [err[b][i] for i in group]
                corr[f"{a}|{b}|{name}"] = {"pearson": float(pearsonr(x, y).statistic), "spearman": float(spearmanr(x, y).statistic)}
        # Is the common error mostly the outcome itself? Correlation of each model's error with the actual points.
        with_actual = {m: float(pearsonr([err[m][i] for i in ids], [actual[i] for i in ids]).statistic) for m in ADVANCED}
        over = [i for i in realistic if all(err[m][i] >= 2 for m in ADVANCED)]
        under = [i for i in ids if all(err[m][i] <= -5 for m in ADVANCED)]
        recurring_over.update(over)
        recurring_under.update(under)
        high = [i for i in ids if actual[i] >= 10]
        rank = {m: {} for m in ADVANCED}
        for m in ADVANCED:
            for p in POS.values():
                order = sorted((i for i in ids if pos[i] == p), key=lambda i: (-preds[m][i]["expected_points"], i))
                rank[m].update({i: r + 1 for r, i in enumerate(order)})
        feats = features.get(str(rid), {})
        for i in ids:
            f = feats.get(str(i)) or {}
            mean_err = mean(err[m][i] for m in ADVANCED)
            club_resid[reference[i]["team_id"]].append((rid, -mean_err))
            seg_rows.append({"round_id": rid, "player_id": i, "position": pos[i], "actual": actual[i],
                             "appeared": bool(results[i]["appeared"]), "realistic": i in realistic,
                             **{m: preds[m][i]["expected_points"] for m in ADVANCED},
                             "apps": f.get("apps"), "prev_apps": f.get("prev_apps"),
                             "prev_points_coverage": f.get("prev_points_coverage"), "points_coverage": f.get("points_coverage"),
                             "has_feature_row": bool(f)})
        per_round.append({
            "round_id": rid, "md": MD[rid], "source": source, "n": len(ids), "realistic": len(realistic),
            "error_correlation": corr, "error_vs_actual_correlation": with_actual,
            "mean_error": {m: mean(err[m].values()) for m in ADVANCED},
            "commonly_overpredicted_realistic": len(over), "commonly_underpredicted_by_5plus": len(under),
            "high_scorers_10plus": [{"player_id": i, "position": pos[i], "actual": actual[i],
                                     **{f"rank_{m}": rank[m][i] for m in ADVANCED},
                                     "in_any_realistic_set": i in realistic} for i in high],
        })
    clubs = []
    for club, vals in club_resid.items():
        by_round = defaultdict(list)
        for rid, v in vals:
            by_round[rid].append(v)
        means = [mean(v) for v in by_round.values()]
        pooled = mean(v for _, v in vals)
        clubs.append({"club": club, "n": len(vals), "mean_actual_minus_pred": pooled, "rounds": len(means),
                      "rounds_same_sign": sum(1 for x in means if x * pooled > 0)})
    clubs.sort(key=lambda c: c["mean_actual_minus_pred"])
    return {"per_round": per_round, "recurring_overpredicted": recurring_over.most_common(15),
            "recurring_underpredicted": recurring_under.most_common(15), "clubs": clubs,
            "segments": segment_table(seg_rows)}


def segment_table(rows: list[dict]) -> dict:
    """Error and within-round ranking quality of each model by the evidence behind the prediction."""
    def segment(r):
        if not r["has_feature_row"]:
            return "no_pd_v1_row"
        cur, prev = (r["apps"] or 0) > 0, (r["prev_apps"] or 0) > 0
        return "current_and_previous" if cur and prev else "current_only" if cur else "previous_only" if prev else "no_history"
    out = {}
    for name, key in (("history_segment", segment),
                      ("prev_points_coverage", lambda r: "n/a" if r["prev_points_coverage"] is None else
                       "lt_0.5" if r["prev_points_coverage"] < 0.5 else "ge_0.5")):
        groups = defaultdict(list)
        for r in rows:
            groups[key(r)].append(r)
        out[name] = {}
        for g, rs in sorted(groups.items()):
            block = {"n": len(rs), "realistic": sum(r["realistic"] for r in rs), "appeared_share": mean(r["appeared"] for r in rs),
                     "mean_actual": mean(r["actual"] for r in rs)}
            for m in ADVANCED:
                block[m] = {"bias": mean(r[m] - r["actual"] for r in rs)}
                by_round = defaultdict(list)
                for r in rs:
                    if r["appeared"]:
                        by_round[r["round_id"]].append(r)
                rhos = [float(spearmanr([r[m] for r in v], [r["actual"] for r in v]).statistic)
                        for v in by_round.values() if len(v) >= 10 and len({r[m] for r in v}) > 1]
                block[m]["spearman_appeared_mean_over_rounds"] = mean(rhos) if rhos else None
            out[name][g] = block
    return out


# ----------------------------------------------------------------------------------------------- DB (read-only)

async def read_db() -> dict:
    from app.core.config import settings
    from app.core.database import create_client
    db = create_client(settings)[settings.mongodb_database]
    q = {"dataset_version": "pd_v1"}
    features = [d async for d in db.prediction_features.find(q, {"_id": 0, "fixtures": 0, "provenance": 0})]
    targets = [d async for d in db.prediction_targets.find(q, {"_id": 0})]
    snaps = [d async for d in db.player_snapshots.find({"season_id": 12}, {"_id": 0, "round_id": 1, "first_synced_at": 1})]
    uefa = [d async for d in db.uefa_club_strength_preseason.find({}, {"_id": 0, "sport5_season_id": 1, "retrieved_at": 1})]
    cutoffs = {}
    async for f in db.fixtures.find({"season_id": 12, "round_id": {"$in": list(ROUNDS)}}, {"round_id": 1, "kickoff": 1}):
        if f.get("kickoff") is not None:
            cutoffs[f["round_id"]] = min(cutoffs.get(f["round_id"], f["kickoff"]), f["kickoff"])
    return {"features": features, "targets": targets, "snapshots": snaps, "uefa": uefa, "cutoffs": cutoffs}


def audit(wf_dir: str, fz_dir: str, data: dict) -> dict:
    feats, targets = data["features"], data["targets"]
    s12_by_round = defaultdict(dict)
    for r in feats:
        if r["season_id"] == 12:
            s12_by_round[str(r["round_id"])][str(r["player_id"])] = r
    miss = {"historical_seasons": missingness([r for r in feats if r["season_id"] in HISTORICAL])}
    for rid in ROUNDS:
        miss[f"s12_round_{rid}"] = missingness([r for r in feats if r["season_id"] == 12 and r["round_id"] == rid])
    return {"label_censoring": censoring_summary([t for t in targets if t["season_id"] in HISTORICAL]),
            "missingness": miss, "quality": quality_checks(feats, targets),
            "chronology": chronology(feats, data["snapshots"], data["uefa"], data["cutoffs"]),
            "shared_errors": shared_errors(wf_dir, fz_dir, s12_by_round)}


# ------------------------------------------------------------------------------------------- label experiment

def realistic_set(preds: dict, ids, pos: dict, models=ADVANCED) -> set[int]:
    out = set()
    for m in models:
        for p, k in RELEVANT_K.items():
            out |= set(sorted((i for i in ids if pos[i] == p), key=lambda i: (-preds[m][i], i))[:k])
    return out


def variant_metrics(vals: dict, ids, results: dict, pos: dict, realistic: set) -> dict:
    a = {i: results[i]["target_points"] for i in ids}
    app = [i for i in ids if results[i]["appeared"]]
    real_app = [i for i in app if i in realistic]
    high = [i for i in ids if a[i] >= 10]
    top = realistic_set({"m": vals}, ids, pos, models=("m",))
    sp = lambda g: float(spearmanr([vals[i] for i in g], [a[i] for i in g]).statistic) if len(g) > 2 else None  # noqa: E731
    return {
        "n": len(ids), "mae": mean(abs(vals[i] - a[i]) for i in ids), "bias": mean(vals[i] - a[i] for i in ids),
        "rmse": math.sqrt(mean((vals[i] - a[i]) ** 2 for i in ids)), "spearman": sp(ids), "spearman_appeared": sp(app),
        "spearman_realistic_appeared": sp(real_app), "prediction_sd": pstdev(vals[i] for i in ids),
        "bias_by_position": {p: mean(vals[i] - a[i] for i in ids if pos[i] == p) for p in POS.values()},
        "high_scorers_10plus": len(high), "high_scorers_in_own_top_k": sum(i in top for i in high),
        "mean_pred_high_scorers": mean(vals[i] for i in high) if high else None,
        "bias_high_scorers": mean(vals[i] - a[i] for i in high) if high else None,
    }


def permutation_importance_gb(model, rows: list, ids: list, results: dict) -> dict:
    """Permutation importance (MAE increase) of a fitted GB v4 on the evaluated round. Diagnostic only."""
    import random
    if model.estimator is None or model.intercept_only:
        return {}
    by_id = {r["player_id"]: r for r in rows}
    rows = [by_id[i] for i in ids]
    X = model._selected(model.encoder.transform(rows))
    y = [results[i]["target_points"] for i in ids]
    base = mean(abs(p - t) for p, t in zip(model.estimator.predict(X), y))
    names = [model.encoder.feature_names[i] for i in model.columns]
    out = {}
    for j, name in enumerate(names):
        incs = []
        for rep in range(5):
            col = [r[j] for r in X]
            random.Random(1000 * j + rep).shuffle(col)
            Xp = [r[:j] + [c] + r[j + 1:] for r, c in zip(X, col)]
            incs.append(mean(abs(max(0.0, p) - t) for p, t in zip(model.estimator.predict(Xp), y)) - base)
        out[name] = mean(incs)
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


async def label_experiment(wf_dir: str, log=print) -> dict:
    from app.core.config import settings
    from app.core.database import create_client
    from app.repositories.fantasy import FantasyRepository
    from . import walk_forward as wf
    from .registry import MODELS

    repo = FantasyRepository(create_client(settings)[settings.mongodb_database])
    reference = await wf.load_season_reference(repo, 12)
    inputs = await wf.load_replay_inputs(repo)
    captured, trainings, pred_rows = {}, {}, {}

    def factory(name, make):
        def build():
            model = make()
            fit, predict = model.fit, model.predict
            def fit_and_keep(training):
                trainings[name] = training
                fit(training)
            def predict_and_keep(rows):
                pred_rows[name] = list(rows)
                return predict(rows)
            model.fit, model.predict = fit_and_keep, predict_and_keep
            captured[name] = model
            return model
        return build

    makers = {b: MODELS[b] for b in BASES}
    makers |= {v: (lambda b, p: (lambda: LabelPolicyGB(b, p)))(b, p) for v, (b, p) in VARIANTS.items()}
    names = list(makers)
    saved = {k: MODELS.get(k) for k in makers}
    out = {"policies": POLICIES, "primary": "historical_labels_v1", "rounds": []}
    try:
        for k, make in makers.items():  # in-process only: the registry module and its file are not changed
            MODELS[k] = factory(k, make)
        ref_rows = {r["player_id"]: r for r in _load(os.path.join(wf_dir, "player_reference.json"))["rows"]}
        for rid in ROUNDS:
            captured.clear(); trainings.clear(); pred_rows.clear()
            rep = await wf.replay_round(repo, inputs, 12, rid, names, reference=reference)
            rep.pop("_targets")
            stored_name = (f"r{rid}_reference_replay_predictions.json" if rid < 289
                           else f"r{rid}_retrospective_reference_replay_predictions.json")
            stored = _load(os.path.join(wf_dir, stored_name))["models"]
            reproduced = {m: rep["models"][m]["predictions_sha256"] == stored[m]["predictions_sha256"] for m in BASES}
            preds = {m: {p["player_id"]: p["expected_points"] for p in rep["models"][m]["predictions"]
                         if not p["abstained"] and p["expected_points"] is not None} for m in names}
            preds["event_v3"] = {p["player_id"]: p["expected_points"] for p in stored["event_v3"]["predictions"]
                                 if not p["abstained"] and p["expected_points"] is not None}
            results = {int(k): v for k, v in _load(os.path.join(wf_dir, f"r{rid}_results.json")).items()
                       if v["target_quality"] in VALID and v["target_points"] is not None}
            ids = sorted(set.intersection(*(set(preds[m]) for m in ADVANCED)) & set(results) & set(ref_rows))
            pos = {i: POS[ref_rows[i]["position_code"]] for i in ids}
            realistic = realistic_set(preds, ids, pos)
            block = {"round_id": rid, "md": MD[rid], "mode": rep["mode"],
                     "evaluation": "retrospective_diagnostic" if rid in (289, 290) else "walk_forward_replay",
                     "baseline_reproduced": reproduced, "population": len(ids), "realistic": len(realistic),
                     "fit": {}, "training_labels": {}, "metrics": {}, "squads": {}, "coverage": {}}
            for m in (*names, "event_v3"):
                if m != "event_v3":
                    fs = captured[m].fit_summary or {}
                    block["fit"][m] = {k: fs.get(k) for k in (
                        "training_rows", "training_target_groups", "excluded_training", "active_feature_names",
                        "dropped_no_variation_features", "missing_feature_counts", "relabel_counts", "iterations",
                        "fit_kind", "appearance_training_rows")}
                    block["training_labels"][m] = label_distribution(trainings[m], captured[m])
                covered = all(i in preds[m] for i in ids)
                block["coverage"][m] = {"predicted": len(preds[m]), "covers_population": covered}
                if not covered:
                    continue
                vals = {i: preds[m][i] for i in ids}
                block["metrics"][m] = variant_metrics(vals, ids, results, pos, realistic)
                sq = select_squad(vals, ids, ref_rows, results)
                block["squads"][m] = {k: sq[k] for k in ("formation", "starters", "bench", "players", "cost",
                                                       "max_per_club", "predicted_starting_xi", "actual_starting_xi",
                                                       "substitute_points", "actual")}
            for m in names:
                base = m.split("__")[0]
                if m in block["squads"] and base != m and base in block["squads"]:
                    old, new_ = set(block["squads"][base]["players"]), set(block["squads"][m]["players"])
                    block["squads"][m]["changed_vs_base"] = {"out": sorted(old - new_), "in": sorted(new_ - old)}
            block["permutation_importance_gb_v4"] = permutation_importance_gb(captured["gb_v4"], pred_rows["gb_v4"], ids, results)
            block["permutation_importance_gb_v4__historical_labels_v1"] = permutation_importance_gb(
                captured["gb_v4__historical_labels_v1"], pred_rows["gb_v4__historical_labels_v1"], ids, results)
            log(f"MD{MD[rid]} reproduced={reproduced} n={len(ids)} " +
                " ".join(f"{m}={block['squads'][m]['actual'] if m in block['squads'] else 'n/a'}" for m in (*names, "event_v3")))
            out["rounds"].append(block)
    finally:
        for k, v in saved.items():
            if v is None:
                MODELS.pop(k, None)
            else:
                MODELS[k] = v
    return out


def main(argv: list[str]) -> None:
    import asyncio
    if argv[:1] == ["audit"] and len(argv) == 4:
        wf_dir, fz_dir, out_dir = argv[1:]
        report = audit(wf_dir, fz_dir, asyncio.run(read_db()))
        name = "feature_audit.json"
    elif argv[:1] == ["labels"] and len(argv) == 3:
        wf_dir, out_dir = argv[1:]
        report = asyncio.run(label_experiment(wf_dir, log=lambda m: print(m, flush=True)))
        name = "historical_labels_experiment.json"
    else:
        raise SystemExit(__doc__)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, name), "x", encoding="utf-8") as f:
        json.dump(report, f, indent=1, sort_keys=True, default=str)
    print("wrote", name)


if __name__ == "__main__":
    main(sys.argv[1:])
