"""Chronological walk-forward backtesting over the shared prediction dataset (read-only).

For every evaluated matchday M (cutoff = its earliest kickoff):
- training data = feature and target rows of matchdays whose last kickoff + RESULT_DELAY is at or
  before M's cutoff (results known before M starts); M itself and anything later is never included;
- each model is fitted from scratch on that data and predicts M's eligible feature rows;
- predictions are scored against M's targets.

Policies
- First matchday / cold start: a matchday with no completed earlier matchday is still evaluated and
  flagged `cold_start`; models may abstain (None), which counts against their coverage.
- Players without prior history (no appearance this season or the previous one) are evaluated and
  reported as the segment `no_prior_history`.
- Matchdays with feature rows but no targets (not played yet) and matchdays with targets but no feature
  rows are not evaluated; they are listed as skipped (the latter can still be training data).
- Target groups: `verified` (official, reconstructed under validated rules, and no-appearance zeros of
  seasons whose rules are verified), `historical_rules_unverified` (past seasons, reported separately),
  and excluded categories (provisional, unavailable, no appearance in a match with an incomplete
  lineup) that never enter accuracy metrics. A missing target is never scored as zero.
- Eligible population: the matchday's feature rows minus stale pool entries (missing_status_code 2) and
  minus duplicate Sport5 identities (same club and name: the record with more appearances is kept).
  Every model is scored on the same population; each model's coverage is reported, and accuracy is
  given both on each model's own predictions and on the rows every model predicted.
- Prices are not used: no reliable pre-matchday prices exist (squad optimisation is out of scope).
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable, Iterable

from .interface import MatchdayRef, PredictionModel, TrainingData, freeze, row_key
from .metrics import mae, rmse, spearman, top_k

DEFAULT_DATASET_VERSION = "pd_v1"
RESULT_DELAY = timedelta(hours=3)  # a match (with extra time) is over within 3 h of kickoff
DEFAULT_TOP_K = 11
GROUPS = ("verified", "historical_rules_unverified")
POINTS_FREE_KEYS = ("price",)  # never passed to models (no reliable pre-matchday prices)
BACKTEST_COLLECTION = "backtest_runs"

LIMITATIONS = [
    "Historical UEFA strength comes from final rankings captured retrospectively (Nov 2026), not point-in-time captures.",
    "Past-season targets are scored with the 2026-10-19 Sport5 rules, which cannot be verified for those seasons; "
    "they are reported separately as historical_rules_unverified.",
    "Past-season targets that need the unknown historical position are provisional or unavailable and are excluded "
    "from accuracy metrics, so past-season populations under-represent goalkeepers, defenders and scorers.",
    "Position-level accuracy is 'verified' only for positions from a pool snapshot taken before the cutoff; "
    "current-season pool positions are retrospective and reported separately.",
    "Players who appear in a matchday without a feature row (debutants, new signings) cannot be predicted and are counted, not scored.",
    "Duplicate Sport5 identities are detected only by club and name in the current pool; older duplicates may remain.",
    "Pre-matchday prices are unavailable; squad optimisation is not backtested.",
]


class BacktestIntegrityError(Exception):
    """The dataset or a split would leak information or is inconsistent; the backtest stops."""


@dataclass
class BacktestInputs:
    features: list[dict]
    targets: list[dict]
    last_kickoff: dict[tuple[int, int], datetime]  # (season, round) -> latest kickoff of the round
    duplicate_identities: list[frozenset[int]] = field(default_factory=list)  # Sport5 ids of one person
    dataset_version: str = DEFAULT_DATASET_VERSION
    fixtures: list[dict] = field(default_factory=list)
    appearances: list[dict] = field(default_factory=list)


def target_group(t: dict) -> str:
    q = t["target_quality"]
    if q == "provisional_assumed_position":
        return "excluded_provisional"
    if q == "unavailable" or t.get("target_points") is None:
        return "excluded_unavailable"
    if q == "no_appearance_lineup_incomplete":
        return "excluded_lineup_doubt"
    return "verified" if t.get("scoring_rules_verified") else "historical_rules_unverified"


def history_segment(row: dict) -> str:
    """Which appearance history a row has before the cutoff (this season / the previous season)."""
    current, previous = (row.get("apps") or 0) > 0, (row.get("prev_apps") or 0) > 0
    if current and previous:
        return "current_and_previous"
    if current:
        return "current_only"
    if previous:
        return "previous_only"
    return "no_prior_history"


def point_coverage_slice(row: dict) -> str:
    """How much of the player's earlier appearances (this and last season) have known points."""
    apps = (row.get("apps") or 0) + (row.get("prev_apps") or 0)
    known = (row.get("points_known_apps") or 0) + (row.get("prev_points_known_apps") or 0)
    if apps == 0:
        return "no_appearances"
    if known == apps:
        return "complete"
    return "partial" if known else "none_known"


def uefa_ranking_slice(row: dict) -> str:
    missing = row.get("team_uefa_missing_ranking") is not False or any(
        f.get("opp_uefa_missing_ranking") is not False for f in row.get("fixtures") or ())
    return "team_or_opponent_unranked" if missing else "both_ranked"


SLICES = {"history": history_segment, "point_coverage": point_coverage_slice, "uefa_ranking": uefa_ranking_slice}
CALIBRATION_BINS = 10


def appearance_summary(pairs: list[tuple[float, bool]]) -> dict:
    """Brier score and calibration buckets for appearance probabilities against observed appearances."""
    if not pairs:
        return {"n": 0, "brier": None, "mean_probability": None, "observed_rate": None, "buckets": []}
    buckets = defaultdict(list)
    for p, y in pairs:
        buckets[min(CALIBRATION_BINS - 1, int(p * CALIBRATION_BINS))].append((p, y))
    return {
        "n": len(pairs),
        "brier": sum((p - y) ** 2 for p, y in pairs) / len(pairs),
        "mean_probability": sum(p for p, _ in pairs) / len(pairs),
        "observed_rate": sum(y for _, y in pairs) / len(pairs),
        "buckets": [{"range": [b / CALIBRATION_BINS, (b + 1) / CALIBRATION_BINS], "n": len(v),
                     "mean_probability": sum(p for p, _ in v) / len(v), "observed_rate": sum(y for _, y in v) / len(v)}
                    for b, v in sorted(buckets.items())],
    }


# --- integrity checks -------------------------------------------------------------------------


def check_feature_rows(rows: list[dict], cutoff: datetime, version: str) -> None:
    keys = Counter(row_key(r) for r in rows)
    if dup := [k for k, n in keys.items() if n > 1]:
        raise BacktestIntegrityError(f"duplicate feature rows {dup[:3]}")
    for r in rows:
        where = f"feature row {row_key(r)}"
        if r.get("dataset_version") != version:
            raise BacktestIntegrityError(f"{where}: dataset version {r.get('dataset_version')} != {version}")
        if r.get("cutoff_at") != cutoff:
            raise BacktestIntegrityError(f"{where}: cutoff {r.get('cutoff_at')} differs from the matchday cutoff {cutoff}")
        src = r.get("max_source_kickoff")
        if src is not None and src >= cutoff:
            raise BacktestIntegrityError(f"{where}: source event {src} at or after the cutoff {cutoff}")
        snap_at = (r.get("provenance") or {}).get("pool_snapshot_synced_at")
        pre_cutoff_snapshot = snap_at is not None and snap_at < cutoff
        if r.get("position_source") == "pool_snapshot_before_cutoff" and not pre_cutoff_snapshot:
            raise BacktestIntegrityError(f"{where}: position labelled pre-cutoff without a pre-cutoff snapshot")
        has_availability = any(r.get(k) is not None for k in ("price", "injured_status_code", "expelled_status_code", "missing_status_code"))
        if has_availability and not (r.get("availability_source") == "pool_snapshot_before_cutoff" and pre_cutoff_snapshot):
            raise BacktestIntegrityError(f"{where}: price/availability without a pre-cutoff pool snapshot")


def check_training(training: TrainingData, evaluated: MatchdayRef) -> None:
    for md in training.matchdays:
        if (md.season_id, md.round_id) == (evaluated.season_id, evaluated.round_id):
            raise BacktestIntegrityError(f"training contains the evaluated matchday {evaluated}")
        if md.last_kickoff + RESULT_DELAY > training.cutoff_at:
            raise BacktestIntegrityError(f"training matchday {md} was not complete before {training.cutoff_at}")
    allowed = {(m.season_id, m.round_id) for m in training.matchdays}
    for rows in (training.features, training.targets):
        if bad := [row_key(r) for r in rows if (r["season_id"], r["round_id"]) not in allowed]:
            raise BacktestIntegrityError(f"training rows outside the training matchdays: {bad[:3]}")


# --- engine -----------------------------------------------------------------------------------


@dataclass
class _Matchday:
    ref: MatchdayRef
    features: list[dict]
    targets: list[dict]


def _matchdays(inputs: BacktestInputs) -> list[_Matchday]:
    features, targets = defaultdict(list), defaultdict(list)
    for r in inputs.features:
        features[(r["season_id"], r["round_id"])].append(r)
    for t in inputs.targets:
        if t.get("dataset_version") != inputs.dataset_version:
            raise BacktestIntegrityError(f"target {row_key(t)} has dataset version {t.get('dataset_version')}")
        targets[(t["season_id"], t["round_id"])].append(t)
    out = []
    for key in set(features) | set(targets):
        if key not in inputs.last_kickoff:
            raise BacktestIntegrityError(f"matchday {key} has no fixtures")
        rows = features.get(key, [])
        cutoffs = {r["cutoff_at"] for r in rows}
        if len(cutoffs) > 1:
            raise BacktestIntegrityError(f"matchday {key} has several cutoffs")
        any_row = (rows or targets[key])[0]
        ref = MatchdayRef(key[0], key[1], any_row["round_index"], next(iter(cutoffs)) if cutoffs else None, inputs.last_kickoff[key])
        out.append(_Matchday(ref, sorted(rows, key=row_key), sorted(targets.get(key, []), key=row_key)))
    out.sort(key=lambda m: (m.ref.cutoff_at or m.ref.last_kickoff, m.ref.season_id, m.ref.round_index))
    return out


def _training(all_mds: list[_Matchday], evaluated: _Matchday, inputs: BacktestInputs) -> TrainingData:
    cutoff = evaluated.ref.cutoff_at
    done = [m for m in all_mds if m is not evaluated and m.ref.last_kickoff + RESULT_DELAY <= cutoff]
    allowed = {(m.ref.season_id, m.ref.round_id) for m in done}
    fixtures = [f for f in inputs.fixtures if (f["season_id"], f["round_id"]) in allowed
                and f.get("is_finished") and f.get("kickoff") is not None
                and f["kickoff"] + RESULT_DELAY <= cutoff]
    fixture_keys = {(f["season_id"], f["id"]) for f in fixtures}
    return TrainingData(
        cutoff_at=cutoff,
        matchdays=tuple(m.ref for m in done),
        features=freeze([_model_view(r) for m in done for r in m.features]),
        targets=freeze([t for m in done for t in m.targets]),
        fixtures=freeze(fixtures),
        appearances=freeze([a for a in inputs.appearances if (a["season_id"], a["fixture_id"]) in fixture_keys]),
    )


def _model_view(row: dict) -> dict:
    return {k: v for k, v in row.items() if k not in POINTS_FREE_KEYS}


def _eligible(rows: list[dict], duplicates: list[frozenset[int]]) -> tuple[list[dict], Counter]:
    excluded = Counter()
    kept = []
    for r in rows:
        if r.get("missing_status_code") == 2:
            excluded["stale_pool_entry"] += 1
        else:
            kept.append(r)
    drop = set()
    by_id = {r["player_id"]: r for r in kept}
    for group in duplicates:
        present = [by_id[p] for p in sorted(group) if p in by_id]
        if len(present) < 2:
            continue
        keep = max(present, key=lambda r: ((r.get("apps") or 0) + (r.get("prev_apps") or 0), -r["player_id"]))
        for r in present:
            if r is not keep and r["team_id"] == keep["team_id"]:
                drop.add(r["player_id"])
    excluded["duplicate_identity"] += len(drop)
    return [r for r in kept if r["player_id"] not in drop], excluded


def _metrics(rows: list[tuple[Any, float, float]], k: int) -> dict:
    keys = [r[0] for r in rows]
    pred = [r[1] for r in rows]
    act = [r[2] for r in rows]
    return {"n": len(rows), "mae": mae(pred, act), "rmse": rmse(pred, act), "spearman": spearman(pred, act),
            "top_k": top_k(pred, act, keys, k)}


def run_backtest(
    inputs: BacktestInputs,
    models: dict[str, Callable[[], PredictionModel]],
    seasons: Iterable[int] | None = None,
    top_k_size: int = DEFAULT_TOP_K,
    generated_at: datetime | None = None,
) -> dict:
    if not models:
        raise BacktestIntegrityError("no models to evaluate")
    season_filter = set(seasons) if seasons is not None else None
    duplicates = [frozenset(g) for g in inputs.duplicate_identities]
    all_mds = _matchdays(inputs)
    names = sorted(models)
    model_info = {}
    matchday_reports, skipped = [], []
    pooled = {n: {g: [] for g in GROUPS} for n in names}
    pooled_common = {g: {n: [] for n in names} for g in GROUPS}
    per_md_scores = {n: {g: [] for g in GROUPS} for n in names}
    pooled_appeared = {n: {g: [] for g in GROUPS} for n in names}
    appeared_md_scores = {n: {g: [] for g in GROUPS} for n in names}
    pooled_segments = {n: {g: defaultdict(list) for g in GROUPS} for n in names}
    fit_summaries = {n: [] for n in names}
    pooled_slices = {n: {g: defaultdict(list) for g in GROUPS} for n in names}
    pooled_appearance = {n: {g: [] for g in GROUPS} for n in names}
    common_md_scores = {g: {n: [] for n in names} for g in GROUPS}
    quality_total = Counter()
    exclusions_total = Counter()

    for md in all_mds:
        ref = md.ref
        if season_filter is not None and ref.season_id not in season_filter:
            continue
        label = {"season_id": ref.season_id, "round_id": ref.round_id, "round_index": ref.round_index}
        if not md.features:
            skipped.append({**label, "reason": "no_feature_rows", "targets": len(md.targets)})
            continue
        if not md.targets:
            skipped.append({**label, "reason": "no_targets_yet", "feature_rows": len(md.features)})
            continue
        check_feature_rows(md.features, ref.cutoff_at, inputs.dataset_version)
        targets = {row_key(t): t for t in md.targets}
        if missing := [row_key(r) for r in md.features if row_key(r) not in targets]:
            raise BacktestIntegrityError(f"matchday {label}: feature rows without targets {missing[:3]} (incomplete split)")
        eligible, excluded = _eligible(md.features, duplicates)
        unpredictable = sum(1 for t in md.targets if t.get("appeared") and not t.get("in_feature_universe"))
        training = _training(all_mds, md, inputs)
        check_training(training, ref)

        predictions = {}
        appearance_predictions = {}
        event_predictions = {}
        abstention_reasons = {}
        for name in names:
            model = models[name]()
            model_info.setdefault(name, {"name": model.name, "version": model.version, "description": model.description,
                                         "is_framework_dummy": model.is_framework_dummy})
            model.fit(training)
            if (summary := getattr(model, "fit_summary", None)) is not None:
                fit_summaries[name].append({**_md_label(ref), **summary})
            out = model.predict(freeze([_model_view(r) for r in eligible]))
            expected = {row_key(r) for r in eligible}
            if set(out) - expected:
                raise BacktestIntegrityError(f"{name} predicted rows outside the evaluated population")
            for v in out.values():
                if v is not None and (not isinstance(v, (int, float)) or not math.isfinite(v)):
                    raise BacktestIntegrityError(f"{name} returned a non-finite prediction {v!r}")
            predictions[name] = out
            explanations = getattr(model, "explanations", {})
            abstention_reasons[name] = {
                row_key(r): explanations.get(row_key(r), {}).get("reason") or "model_returned_no_prediction"
                for r in eligible if out.get(row_key(r)) is None
            }
            if getattr(model, "is_exploratory", False):
                model_info[name]["is_exploratory"] = True
            if hasattr(model, "predict_appearance"):
                probs = model.predict_appearance(freeze([_model_view(r) for r in eligible]))
                if set(probs) - expected:
                    raise BacktestIntegrityError(f"{name} gave appearance probabilities outside the evaluated population")
                for v in probs.values():
                    if v is not None and (not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 1):
                        raise BacktestIntegrityError(f"{name} returned an invalid appearance probability {v!r}")
                appearance_predictions[name] = probs
            if hasattr(model, "predict_events"):
                event_predictions[name] = model.predict_events()

        groups = defaultdict(list)
        quality = Counter()
        for r in eligible:
            t = targets[row_key(r)]
            quality[t["target_quality"]] += 1
            groups[target_group(t)].append(r)
        quality_total.update(quality)
        exclusions_total.update(excluded)
        exclusions_total["appeared_without_feature_row"] += unpredictable
        for g, rows in groups.items():
            if g.startswith("excluded_"):
                exclusions_total[g] += len(rows)

        per_model = {}
        for name in names:
            per_model[name] = {"coverage": {}, "groups": {}, "appeared": {}, "segments": {}, "positions": {},
                               "abstentions": {"all_eligible": dict(sorted(Counter(abstention_reasons[name].values()).items()))}}
            for g in GROUPS:
                rows = groups.get(g, [])
                per_model[name]["abstentions"][g] = dict(sorted(Counter(
                    abstention_reasons[name][row_key(r)] for r in rows if row_key(r) in abstention_reasons[name]).items()))
                scored = [(row_key(r), predictions[name].get(row_key(r)), targets[row_key(r)]["target_points"]) for r in rows]
                valid = [s for s in scored if s[1] is not None]
                per_model[name]["coverage"][g] = {"eligible": len(rows), "predicted": len(valid),
                                                  "rate": len(valid) / len(rows) if rows else None}
                m = _metrics(valid, top_k_size)
                per_model[name]["groups"][g] = m
                pooled[name][g].extend(valid)
                if valid:
                    per_md_scores[name][g].append(m)
                # Diagnostic only: players who actually appeared (the primary population stays all candidates).
                appeared = [s for r, s in zip(rows, scored) if s[1] is not None and targets[row_key(r)].get("appeared")]
                per_model[name]["appeared"][g] = am = _metrics(appeared, top_k_size)
                pooled_appeared[name][g].extend(appeared)
                if appeared:
                    appeared_md_scores[name][g].append(am)
                seg = defaultdict(list)
                for r, s in zip(rows, scored):
                    if s[1] is not None:
                        seg[history_segment(r)].append(s)
                        pooled_segments[name][g][history_segment(r)].append(s)
                        for slice_name, fn in SLICES.items():
                            pooled_slices[name][g][f"{slice_name}:{fn(r)}"].append(s)
                per_model[name]["segments"][g] = {k: {"n": len(v), "mae": mae([x[1] for x in v], [x[2] for x in v])} for k, v in seg.items()}
                pos = defaultdict(list)
                for r, s in zip(rows, scored):
                    if s[1] is None or r.get("position_code") is None:
                        continue
                    basis = {"pool_snapshot_before_cutoff": "verified", "current_season_pool": "retrospective_same_season"}.get(r.get("position_source"))
                    if basis:
                        pos[f"{basis}:{r['position_code']}"].append(s)
                per_model[name]["positions"][g] = {k: {"n": len(v), "mae": mae([x[1] for x in v], [x[2] for x in v])} for k, v in sorted(pos.items())}

        # Appearance probabilities: every eligible row has an observed label except no-appearances in a
        # match with an incomplete lineup; seasons are split by whether their scoring rules are verified.
        for name, probs in appearance_predictions.items():
            per_group = defaultdict(list)
            for r in eligible:
                t = targets[row_key(r)]
                p = probs.get(row_key(r))
                if p is None or t["target_quality"] == "no_appearance_lineup_incomplete":
                    continue
                per_group["verified" if t.get("scoring_rules_verified") else "historical_rules_unverified"].append((p, bool(t.get("appeared"))))
            per_model[name]["appearance"] = {}
            for g in GROUPS:
                pooled_appearance[name][g].extend(per_group.get(g, []))
                summary = appearance_summary(per_group.get(g, []))
                per_model[name]["appearance"][g] = {k: summary[k] for k in ("n", "brier", "mean_probability", "observed_rate")}

        for name, events in event_predictions.items():
            per_model[name]["events"] = event_diagnostics(events, targets, inputs.fixtures, ref)

        common = {}
        for g in GROUPS:
            rows = groups.get(g, [])
            both = [r for r in rows if all(predictions[n].get(row_key(r)) is not None for n in names)]
            common[g] = {"n": len(both), "excluded_vs_population": len(rows) - len(both), "per_model": {}}
            for name in names:
                sc = [(row_key(r), predictions[name][row_key(r)], targets[row_key(r)]["target_points"]) for r in both]
                m = _metrics(sc, top_k_size)
                common[g]["per_model"][name] = m
                pooled_common[g][name].extend(sc)
                if sc:
                    common_md_scores[g][name].append(m)

        matchday_reports.append({
            **label, "cutoff_at": ref.cutoff_at, "cold_start": training.is_empty,
            "training": {"matchdays": len(training.matchdays), "targets": len(training.targets),
                         "first": _md_label(training.matchdays[0]) if training.matchdays else None,
                         "last": _md_label(training.matchdays[-1]) if training.matchdays else None},
            "population": {"feature_rows": len(md.features), "eligible": len(eligible), "excluded": dict(excluded),
                           "appeared_without_feature_row": unpredictable,
                           "groups": {g: len(v) for g, v in sorted(groups.items())},
                           "no_prior_history": sum(history_segment(r) == "no_prior_history" for r in eligible),
                           "uefa_retrospective_rows": sum(not r.get("team_uefa_point_in_time") for r in eligible)},
            "target_quality": dict(sorted(quality.items())),
            "models": per_model,
            "common_population": common,
        })

    if not matchday_reports:
        raise BacktestIntegrityError("no matchday could be evaluated")
    aggregate = {name: {g: _aggregate(pooled[name][g], per_md_scores[name][g], top_k_size) for g in GROUPS} for name in names}
    for name in names:
        for g in GROUPS:
            elig = sum(m["models"][name]["coverage"][g]["eligible"] for m in matchday_reports)
            pred = sum(m["models"][name]["coverage"][g]["predicted"] for m in matchday_reports)
            aggregate[name][g]["coverage"] = {"eligible": elig, "predicted": pred, "rate": pred / elig if elig else None}
            reasons = Counter()
            for md in matchday_reports:
                reasons.update(md["models"][name]["abstentions"][g])
            aggregate[name][g]["abstentions"] = dict(sorted(reasons.items()))
    for name in names:
        for g in GROUPS:
            aggregate[name][g]["appeared_diagnostic"] = _aggregate(pooled_appeared[name][g], appeared_md_scores[name][g], top_k_size)
            aggregate[name][g]["slices"] = {
                key: {"n": len(v), "mae": mae([x[1] for x in v], [x[2] for x in v]), "rmse": rmse([x[1] for x in v], [x[2] for x in v])}
                for key, v in sorted(pooled_slices[name][g].items())
            }
            if pooled_appearance[name][g] or name in {n for n in names if any("appearance" in m["models"][n] for m in matchday_reports)}:
                aggregate[name][g]["appearance"] = appearance_summary(pooled_appearance[name][g])
            aggregate[name][g]["segments"] = {
                seg: {"n": len(v), "mae": mae([x[1] for x in v], [x[2] for x in v]), "rmse": rmse([x[1] for x in v], [x[2] for x in v])}
                for seg, v in sorted(pooled_segments[name][g].items())
            }
    common_aggregate = {g: {n: _aggregate(pooled_common[g][n], common_md_scores[g][n], top_k_size) for n in names} for g in GROUPS}

    evaluated = [m for m in matchday_reports]
    report = {
        "report_type": "walk_forward_backtest",
        "dataset_version": inputs.dataset_version,
        "input_fingerprint": input_fingerprint(inputs),
        "models": [{**model_info[n], **({"fit_summaries": fit_summaries[n]} if fit_summaries[n] else {})} for n in names],
        "config": {"seasons": sorted(season_filter) if season_filter else "all", "top_k": top_k_size,
                   "result_delay_hours": RESULT_DELAY.total_seconds() / 3600, "groups": list(GROUPS),
                   "training_scope": "all earlier completed matchdays, any season"},
        "periods": {
            "evaluated_first": _md_label_dict(evaluated[0]), "evaluated_last": _md_label_dict(evaluated[-1]),
            "evaluated_matchdays": len(evaluated), "cold_start_matchdays": [_md_label_dict(m) for m in evaluated if m["cold_start"]],
            "training_first": next((m["training"]["first"] for m in evaluated if m["training"]["first"]), None),
        },
        "target_quality": dict(sorted(quality_total.items())),
        "exclusions": dict(sorted(exclusions_total.items())),
        "skipped_matchdays": skipped,
        "aggregate": aggregate,
        "common_population": common_aggregate,
        "matchdays": matchday_reports,
        "limitations": LIMITATIONS,
    }
    report["evaluation_mode"] = ("exploratory_retrospective_unverified"
                                  if any(m.get("is_exploratory") for m in report["models"]) else "strict")
    if report["evaluation_mode"] != "strict":
        from .position_evaluation import WARNING

        report["limitations"] = [*LIMITATIONS, WARNING]
    report["report_fingerprint"] = hashlib.sha256(json.dumps(report, default=str, sort_keys=True).encode()).hexdigest()
    report["generated_at"] = generated_at
    return report


def _aggregate(pooled_rows: list, md_metrics: list[dict], k: int) -> dict:
    pred = [r[1] for r in pooled_rows]
    act = [r[2] for r in pooled_rows]
    sp = [m["spearman"] for m in md_metrics if m["spearman"] is not None]
    tk = [m["top_k"] for m in md_metrics if m["top_k"] is not None]
    caps = [t["capture"] for t in tk if t["capture"] is not None]
    return {
        "n": len(pooled_rows), "mae": mae(pred, act), "rmse": rmse(pred, act),
        "spearman_mean": sum(sp) / len(sp) if sp else None, "spearman_matchdays": len(sp),
        "spearman_undefined_matchdays": len(md_metrics) - len(sp),
        "top_k": k, "top_k_precision_mean": sum(t["precision"] for t in tk) / len(tk) if tk else None,
        "top_k_capture_mean": sum(caps) / len(caps) if caps else None, "top_k_matchdays": len(tk),
    }


def _md_label(ref: MatchdayRef) -> dict:
    return {"season_id": ref.season_id, "round_index": ref.round_index}


def _md_label_dict(m: dict) -> dict:
    return {"season_id": m["season_id"], "round_index": m["round_index"]}


def input_fingerprint(inputs: BacktestInputs) -> str:
    h = hashlib.sha256(inputs.dataset_version.encode())
    for r in sorted(inputs.features, key=row_key):
        h.update(repr((row_key(r), r.get("cutoff_at"), r.get("max_source_kickoff"), r.get("built_at"))).encode())
    for t in sorted(inputs.targets, key=row_key):
        h.update(repr((row_key(t), t.get("target_points"), t.get("target_quality"))).encode())
    for rows, key in ((inputs.fixtures, lambda f: (f["season_id"], f["id"])),
                      (inputs.appearances, lambda a: (a["season_id"], a["fixture_id"], a["player_id"]))):
        for r in sorted(rows, key=key):
            h.update(json.dumps(r, default=str, sort_keys=True).encode())
    return h.hexdigest()


# --- loading, reporting, storage --------------------------------------------------------------


async def load_backtest_inputs(repo, dataset_version: str = DEFAULT_DATASET_VERSION) -> BacktestInputs:
    """Read-only load of one dataset version plus round kickoff times and duplicate identities."""
    features = await repo.documents("prediction_features", {"dataset_version": dataset_version})
    targets = await repo.documents("prediction_targets", {"dataset_version": dataset_version})
    last = {}
    fixtures = await repo.documents("fixtures", {})
    for f in fixtures:
        if f.get("kickoff") is None:
            continue
        key = (f["season_id"], f["round_id"])
        last[key] = max(last.get(key, f["kickoff"]), f["kickoff"])
    groups = defaultdict(set)
    for p in await repo.documents("players", {}):
        if p.get("name"):
            groups[(p["team_id"], " ".join(p["name"].split()))].add(p["id"])
    duplicates = [frozenset(ids) for ids in groups.values() if len(ids) > 1]
    from .event_history import prepare_event_history

    appearances = await repo.documents("player_match_stats", {"source": "reconstructed"})
    raw = await repo.documents("fixture_results", {})
    event_fixtures, event_appearances = prepare_event_history(fixtures, appearances, raw)
    return BacktestInputs(features, targets, last, duplicates, dataset_version, event_fixtures, event_appearances)


def event_diagnostics(predictions: dict, targets: dict, fixtures: list[dict], ref: MatchdayRef) -> dict:
    """Score event expectations only after prediction; never pass evaluated outcomes to a model."""
    out = {}
    for predicted, observed in (("minutes", "minutes"), ("goals", "goals"), ("assists", "assists"),
                                ("clean_sheet_60_probability", "clean_sheet_60")):
        pairs = [(p[predicted], targets[k][observed]) for k, p in predictions.items()
                 if k in targets and p.get(predicted) is not None and targets[k].get(observed) is not None
                 and targets[k].get("target_quality") != "no_appearance_lineup_incomplete"]
        out[predicted] = {"n": len(pairs), "mae": mae([p for p, _ in pairs], [y for _, y in pairs]),
                          "mean_predicted": sum(p for p, _ in pairs) / len(pairs) if pairs else None,
                          "mean_observed": sum(y for _, y in pairs) / len(pairs) if pairs else None}
        if predicted == "clean_sheet_60_probability":
            out[predicted]["brier"] = appearance_summary(pairs)["brier"]
    actual = {(f["id"], team): goals for f in fixtures
              if f["season_id"] == ref.season_id and f["round_id"] == ref.round_id
              for team, goals in ((f["team_a_id"], f.get("team_a_goals")), (f["team_b_id"], f.get("team_b_goals")))
              if goals is not None}
    team = {(f["fixture_id"], p["team_id"]): (f["team_goals"], f["team_clean_sheet_probability"], f["opponent_team_id"])
            for p in predictions.values() for f in p.get("fixtures", ())}
    pairs = [(v[0], actual[k]) for k, v in team.items() if k in actual]
    out["team_goals"] = {"n": len(pairs), "mae": mae([p for p, _ in pairs], [y for _, y in pairs])}
    out["team_clean_sheet"] = appearance_summary(
        [(v[1], actual[(k[0], v[2])] == 0) for k, v in team.items() if (k[0], v[2]) in actual])
    return out


def format_report(report: dict) -> list[str]:
    def f(x, digits=3):
        return "-" if x is None else f"{x:.{digits}f}"
    out = [f"Walk-forward backtest  dataset {report['dataset_version']}  fingerprint {report['report_fingerprint'][:12]}"]
    if report.get("evaluation_mode", "strict") != "strict":
        out.append("  EXPLORATORY: retrospective/unverified position inputs; NOT fully leakage-free historical performance.")
    for m in report["models"]:
        out.append(f"  model {m['name']} v{m['version']}{'  [FRAMEWORK DUMMY - not one of the planned algorithms]' if m['is_framework_dummy'] else ''}")
    p = report["periods"]
    out.append(f"  evaluated {p['evaluated_matchdays']} matchdays: S{p['evaluated_first']['season_id']} R{p['evaluated_first']['round_index']}"
               f" .. S{p['evaluated_last']['season_id']} R{p['evaluated_last']['round_index']}; cold start {p['cold_start_matchdays']}")
    out.append(f"  skipped {[(s['season_id'], s['round_index'], s['reason']) for s in report['skipped_matchdays']]}")
    out.append(f"  target quality {report['target_quality']}")
    out.append(f"  exclusions {report['exclusions']}")
    for g in GROUPS:
        out.append(f"  [{g}]")
        for name, groups in report["aggregate"].items():
            a = groups[g]
            out.append(f"    {name:<22} n {a['n']:>6}  coverage {f(a['coverage']['rate'])}  MAE {f(a['mae'])}  RMSE {f(a['rmse'])}  "
                       f"Spearman {f(a['spearman_mean'])} ({a['spearman_matchdays']} md, {a['spearman_undefined_matchdays']} undefined)  "
                       f"top-{a['top_k']} precision {f(a['top_k_precision_mean'])} capture {f(a['top_k_capture_mean'])}")
            if a.get("abstentions"):
                out.append(f"      abstentions {a['abstentions']}")
        for name, a in report["common_population"][g].items():
            out.append(f"    common  {name:<14} n {a['n']:>6}  MAE {f(a['mae'])}  RMSE {f(a['rmse'])}  Spearman {f(a['spearman_mean'])}")
    out.append("  limitations:")
    out += [f"    - {line}" for line in report["limitations"]]
    return out


async def write_report(repo, report: dict, written_at: datetime) -> None:
    """Opt-in: store the report (one document per run, keyed by its fingerprint)."""
    doc = {**report, "run_id": report["report_fingerprint"]}
    await repo.upsert(BACKTEST_COLLECTION, [json.loads(json.dumps(doc, default=str))], ("run_id",), written_at)
