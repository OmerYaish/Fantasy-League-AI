"""Read-only walk-forward replay of the registered models for completed rounds of a season.

The replay reproduces, for a past round, what a prediction freeze would have produced before that round's
deadline, then scores it (individual metrics and legal squads). Nothing is written to MongoDB; stored pd_v1,
freezes and the ledger are never modified. Outputs are plain dicts the caller may save locally.

Chronology (identical to `app.prediction.freeze.build_freeze`, whose code path is mirrored):
- prediction time = the round's cutoff (earliest kickoff) minus `SIMULATED_LEAD`;
- target-round features are built in memory by the pd_v1 builder from sources strictly before the cutoff;
- training = stored pd_v1 matchdays whose last kickoff + 3 h precedes the cutoff (plus completed rounds
  missing from pd_v1, rebuilt at their own cutoffs exactly as freezes do); every later round and the target
  round itself are removed from the training inputs before fitting (`strip_after`) and `check_training` is
  asserted;
- the round's results are attached only after every model has predicted.

Season-wide reference (mode `reference`): the project owner confirmed that Sport5 fantasy prices, positions and
the selectable pool did not change during the 2026/27 season. The reference is the approved Sport5 selection
snapshot's selectable players with the position, price and club recorded by every stored Sport5 capture (all
sources must agree; any conflict excludes the player). A player is included in a round only if he appears in the
earliest stored source or in a source captured before that round's cutoff, so players added to Sport5's pool by a
later correction are never back-filled. The reference rows are handed to the unchanged models as a pool snapshot
dated `SIMULATED_LEAD` before the cutoff - that is the stated invariance, not an observed capture - and their
availability flags are blanked and labelled `not_captured_before_cutoff` (historical availability is unknown;
injury, suspension and missing flags change between rounds and are never copied from other rounds). Prices are
never model inputs (`POINTS_FREE_KEYS`); they are used only by the squad optimizer.

Mode `capture` replays a round from its own frozen snapshot and population (used to validate that the replay
reproduces a genuine freeze exactly).
"""
from __future__ import annotations

import copy
import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Iterable, Mapping

from app.core.canonical import canonical_sha256
from app.services.deadlines import from_mongo_utc, sport5_zone, to_sport5_naive
from app.services.prediction_dataset import build_dataset, load_inputs
from app.services.sport5_selection import SELECTION

from .backtest import (
    RESULT_DELAY, _eligible, _matchdays, _model_view, _training, check_feature_rows, check_training, input_fingerprint,
    load_backtest_inputs, target_group,
)
from .error_decomposition import decompose_predictions
from .freeze import (
    FreezeError, _jsonable, completed_rounds_missing_targets, extend_training, normalize_snapshot_times,
    snapshot_rows_for_builder, use_round_captures,
)
from .interface import freeze, row_key
from .metrics import mae, rmse, spearman
from .registry import MODELS

SIMULATED_LEAD = timedelta(minutes=30)
REFERENCE_FIELDS = ("team_id", "position_code", "price")
AVAILABILITY_FIELDS = ("injured_status_code", "expelled_status_code", "missing_status_code")
UNKNOWN_AVAILABILITY = "not_captured_before_cutoff"
POSITION_BASIS = "season_fixed_reference (owner-confirmed 2026/27 invariance)"


class ReplayError(Exception):
    """A replay cannot be made without leakage or invented data; nothing was produced."""


# --- season-wide reference -------------------------------------------------------------------------


@dataclass
class SeasonReference:
    season_id: int
    selection_snapshot_id: str
    rows: dict[int, dict]  # player -> {team_id, position_code, price}
    first_seen: dict[int, datetime]  # player -> earliest capture time (UTC, aware) of any source containing him
    earliest_source_at: datetime
    sources: list[dict] = field(default_factory=list)
    conflicts: dict[int, dict] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def population(self, cutoff_utc: datetime) -> list[int]:
        """Players selectable for a round: first seen in the earliest source or in a source before the cutoff."""
        limit = max(cutoff_utc, self.earliest_source_at)
        return sorted(pid for pid, seen in self.first_seen.items() if pid in self.rows and seen <= limit)

    def table(self) -> list[dict]:
        return [{"player_id": pid, **self.rows[pid], "first_seen": self.first_seen[pid].isoformat(),
                 "selection_snapshot": self.selection_snapshot_id} for pid in sorted(self.rows)]


def build_reference(season_id: int, selection: Mapping[str, Any], sources: Iterable[dict]) -> SeasonReference:
    """Pure. `sources`: [{"name", "captured_at" (aware UTC), "rows": {player: {team_id, position_code, price}}}]."""
    sources = sorted(sources, key=lambda s: (s["captured_at"], s["name"]))
    if not sources:
        raise ReplayError("no stored Sport5 pool source")
    selectable = set(selection["selectable_ids"])
    rows, first_seen, conflicts, warnings = {}, {}, {}, []
    for pid in sorted(selectable):
        seen = [s for s in sources if pid in s["rows"]]
        if not seen:
            warnings.append(f"player {pid} is selectable but absent from every stored source; excluded")
            continue
        values = {f: {s["rows"][pid].get(f) for s in seen} for f in REFERENCE_FIELDS}
        bad = {f: sorted(v, key=str) for f, v in values.items() if len(v) != 1 or None in v}
        if bad:
            conflicts[pid] = bad
            continue
        rows[pid] = {f: next(iter(values[f])) for f in REFERENCE_FIELDS}
        first_seen[pid] = seen[0]["captured_at"]
    if conflicts:
        warnings.append(f"{len(conflicts)} selectable players have inconsistent or missing values across sources; excluded")
    earliest = sources[0]["captured_at"]
    late = sum(1 for t in first_seen.values() if t > earliest)
    if late:
        warnings.append(f"{late} selectable players first appear after the earliest source; they join only rounds whose "
                        "cutoff follows their first capture")
    return SeasonReference(season_id, selection["snapshot_id"], rows, first_seen, earliest,
                           [{"name": s["name"], "captured_at": s["captured_at"].isoformat(), "rows": len(s["rows"])} for s in sources],
                           conflicts, warnings)


async def load_season_reference(repo, season_id: int) -> SeasonReference:
    """Read-only: the approved selection plus every stored Sport5 pool source of the season."""
    selection = await repo.document(SELECTION, {"season_id": season_id})
    if not selection:
        raise ReplayError(f"season {season_id} has no approved Sport5 selection snapshot")
    sources = []
    for c in await repo.documents("pool_captures", {"season_id": season_id}):
        if canonical_sha256(c["players"]) != c["rows_sha256"]:
            raise ReplayError(f"pool capture {c['capture_id']} fails its checksum")
        sources.append({"name": f"pool_capture:{c['round_id']}:{c['capture_id']}", "captured_at": from_mongo_utc(c["captured_at"]),
                        "rows": {p["player_id"]: {f: p.get(f) for f in REFERENCE_FIELDS} for p in c["players"]}})
    legacy: dict[int, list[dict]] = {}
    for d in await repo.documents("player_snapshots", {"season_id": season_id}):
        if d.get("capture_id"):
            continue  # rows written from an append-only capture are already covered above
        legacy.setdefault(d["round_id"], []).append(d)
    for round_id, docs in sorted(legacy.items()):
        times = [from_mongo_utc(d["first_synced_at"]) for d in docs if d.get("first_synced_at")]
        if not times:
            continue
        sources.append({"name": f"legacy_player_snapshots:{round_id}", "captured_at": max(times),
                        "rows": {d["player_id"]: {f: d.get(f) for f in REFERENCE_FIELDS} for d in docs}})
    return build_reference(season_id, selection, sources)


def reference_snapshot(reference: SeasonReference, ids: Iterable[int], captured_at: datetime) -> dict:
    """The reference rows as a pool snapshot for the builder; availability flags are deliberately absent."""
    rows = [{"player_id": pid, **reference.rows[pid], **{f: None for f in AVAILABILITY_FIELDS}, "official_points": None}
            for pid in sorted(ids)]
    return {"captured_at": captured_at, "rows": rows, "rows_sha256": canonical_sha256(rows)}


def blank_availability(row: dict) -> dict:
    """Historical availability is unknown: the explicit label the unchanged models already understand."""
    out = dict(row)
    out.update({f: None for f in AVAILABILITY_FIELDS}, price=None, availability_source=UNKNOWN_AVAILABILITY)
    out["provenance"] = {**(row.get("provenance") or {}), "position_basis": POSITION_BASIS,
                         "availability_basis": "historical availability unknown; never copied from other rounds"}
    return out


def strip_after(bt, cutoff: datetime, target: tuple[int, int]) -> dict:
    """Remove from the training inputs every round not completed before the cutoff, and the target round."""
    allowed = {k for k, last in bt.last_kickoff.items() if last + RESULT_DELAY <= cutoff and k != target}
    before = (len(bt.features), len(bt.targets))
    bt.targets = [t for t in bt.targets if (t["season_id"], t["round_id"]) in allowed]
    bt.features = [f for f in bt.features if (f["season_id"], f["round_id"]) in allowed]
    return {"features_removed": before[0] - len(bt.features), "targets_removed": before[1] - len(bt.targets)}


# --- replay --------------------------------------------------------------------------------------


@dataclass
class ReplayInputs:
    """Loaded once per run; every replay works on copies."""
    dataset: Any
    backtest: Any


async def load_replay_inputs(repo) -> ReplayInputs:
    ds = await load_inputs(repo)
    normalize_snapshot_times(ds)
    return ReplayInputs(ds, await load_backtest_inputs(repo))


def _copy_inputs(inputs: ReplayInputs):
    ds = copy.copy(inputs.dataset)
    ds.pool_snapshots = list(inputs.dataset.pool_snapshots)
    bt = copy.copy(inputs.backtest)
    bt.features, bt.targets = list(inputs.backtest.features), list(inputs.backtest.targets)
    return ds, bt


async def replay_round(repo, inputs: ReplayInputs, season_id: int, round_id: int, model_names: Iterable[str], *,
                       reference: SeasonReference | None = None, frozen_snapshot: dict | None = None,
                       frozen_population: Iterable[int] | None = None) -> dict:
    """One round's predictions as of its simulated pre-deadline time, then its in-memory results (kept apart)."""
    if (reference is None) == (frozen_snapshot is None):
        raise ReplayError("give either a season reference or a frozen snapshot")
    ds, bt = _copy_inputs(inputs)
    fixtures = [f for f in ds.fixtures if (f["season_id"], f["round_id"]) == (season_id, round_id) and f.get("kickoff")]
    if not fixtures:
        raise ReplayError(f"round {round_id} has no fixtures")
    cutoff = min(f["kickoff"] for f in fixtures)  # Sport5 naive local
    cutoff_aware = cutoff.replace(tzinfo=sport5_zone())
    predicted_at = cutoff - SIMULATED_LEAD
    if reference is not None:
        mode = "reference"
        population = reference.population(cutoff_aware)
        snapshot = reference_snapshot(reference, population, (cutoff_aware - SIMULATED_LEAD))
    else:
        mode = "capture"
        population = sorted(frozen_population)
        snapshot = {"captured_at": datetime.fromisoformat(frozen_snapshot["captured_at"]), "rows": frozen_snapshot["rows"],
                    "rows_sha256": frozen_snapshot["rows_sha256"]}
        if to_sport5_naive(snapshot["captured_at"]) >= cutoff:
            raise ReplayError("the frozen snapshot is not before the cutoff")

    missing = completed_rounds_missing_targets(ds, bt, (season_id, round_id), min(cutoff, predicted_at))
    extension_snapshots = await use_round_captures(repo, ds, missing)
    ds.pool_snapshots = [s for s in ds.pool_snapshots if (s["season_id"], s["round_id"]) != (season_id, round_id)]
    ds.pool_snapshots += snapshot_rows_for_builder(snapshot, season_id, round_id)
    build = build_dataset(ds, predicted_at)  # in memory; raises on any feature source at or after a cutoff
    target_rows = [r for r in build.features if (r["season_id"], r["round_id"]) == (season_id, round_id)]
    if mode == "reference":
        target_rows = [blank_availability(r) for r in target_rows]
    round_targets = {t["player_id"]: t for t in build.targets if (t["season_id"], t["round_id"]) == (season_id, round_id)}
    # completed rounds missing from pd_v1 (e.g. the previous matchday) are added exactly as freezes add them;
    # extend_training takes only those rounds, never the target round or a later one
    extension = extend_training(bt, build, missing, cutoff) if missing else None
    del build  # the round's results stay in `round_targets` and are not touched until every model has predicted
    removed = strip_after(bt, cutoff, (season_id, round_id))
    bt.features = bt.features + target_rows
    mds = _matchdays(bt)
    md = next(m for m in mds if (m.ref.season_id, m.ref.round_id) == (season_id, round_id))
    if md.targets:
        raise ReplayError("target-round results reached the training inputs")
    check_feature_rows(md.features, md.ref.cutoff_at, bt.dataset_version)
    eligible, excluded_counts = _eligible(md.features, bt.duplicate_identities)
    pop = set(population)
    outside = [r["player_id"] for r in eligible if r["player_id"] not in pop]
    eligible = [r for r in eligible if r["player_id"] in pop]
    training = _training(mds, md, bt)
    check_training(training, md.ref)
    if any((t["season_id"], t["round_id"]) == (season_id, round_id) for t in training.targets):
        raise ReplayError("training contains target-round results")

    view = freeze([_model_view(r) for r in eligible])
    models = {}
    for name in model_names:
        model = MODELS[name]()
        model.fit(training)
        preds = model.predict(view)
        probs = model.predict_appearance(view) if hasattr(model, "predict_appearance") else {}
        explanations = getattr(model, "explanations", {}) or {}
        rows = []
        for r in eligible:
            k = row_key(r)
            v, p = preds.get(k), probs.get(k)
            e = explanations.get(k) or {}
            rows.append(_jsonable({
                "player_id": r["player_id"], "team_id": r["team_id"], "expected_points": v,
                "abstained": v is None, "abstention_reason": e.get("reason") if v is None else None,
                "appearance_probability": p, "points_given_appearance": (v / p) if v is not None and p else None,
            }))
        models[name] = {"name": name, "version": model.version, "predictions": rows,
                        "predictions_sha256": canonical_sha256(rows),
                        "coverage": {"eligible": len(rows), "predicted": sum(not x["abstained"] for x in rows),
                                     "abstentions": dict(Counter(x["abstention_reason"] or "unspecified" for x in rows if x["abstained"]))}}

    round_index = md.ref.round_index
    return {
        "mode": mode, "season_id": season_id, "round_id": round_id, "round_index": round_index,
        "cutoff_local": cutoff.isoformat(), "simulated_prediction_time_local": predicted_at.isoformat(),
        "training": {"matchdays": [[m.season_id, m.round_index] for m in training.matchdays],
                     "last_training_matchday_kickoff": max((m.last_kickoff for m in training.matchdays), default=None),
                     "targets": len(training.targets), "features": len(training.features), "removed_later_rounds": removed,
                     "extension": extension, "extension_snapshots": extension_snapshots,
                     "input_fingerprint": input_fingerprint(bt)},
        "snapshot": {"basis": "season_fixed_reference" if mode == "reference" else "frozen_pre_deadline_capture",
                     "captured_at": snapshot["captured_at"].isoformat(), "rows_sha256": snapshot["rows_sha256"],
                     "rows": len(snapshot["rows"])},
        "population": {"reference_population": len(population), "feature_rows": len(md.features), "eligible": len(eligible),
                       "excluded_counts": dict(excluded_counts), "outside_population": len(outside),
                       "team_conflicts": sum(1 for r in eligible if r.get("team_conflict")),
                       "position_sources": dict(Counter(r.get("position_source") for r in eligible)),
                       "availability_sources": dict(Counter(r.get("availability_source") for r in eligible)),
                       "eligible_rows": [{"player_id": r["player_id"], "team_id": r["team_id"], "position_code": r.get("position_code"),
                                          "price": (reference.rows[r["player_id"]]["price"] if reference is not None else
                                                    _snapshot_price(frozen_snapshot, r["player_id"])),
                                          "apps": r.get("apps"), "prev_apps": r.get("prev_apps"), "team_source": r.get("team_source"),
                                          "availability_source": r.get("availability_source"),
                                          **{f: r.get(f) for f in AVAILABILITY_FIELDS}} for r in eligible]},
        "models": models,
        "_targets": round_targets,  # results, attached after prediction; callers must not save them with predictions
    }


def _snapshot_price(snapshot: Mapping | None, pid: int):
    for r in (snapshot or {}).get("rows", ()):
        if r["player_id"] == pid:
            return r.get("price")
    return None


# --- scoring -------------------------------------------------------------------------------------


def _auc(scores: list[float], labels: list[bool]) -> float | None:
    pos, neg = sum(labels), len(labels) - sum(labels)
    if not pos or not neg:
        return None
    order = sorted(range(len(scores)), key=lambda i: scores[i])
    ranks = [0.0] * len(scores)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and scores[order[j + 1]] == scores[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return (sum(r for r, l in zip(ranks, labels) if l) - pos * (pos + 1) / 2) / (pos * neg)


def individual_metrics(predictions: Mapping[int, Mapping], targets: Mapping[int, Mapping], ids: Iterable[int], k: int = 11) -> dict:
    """MAE/RMSE/Spearman/bias, top-k capture, appearance Brier/AUC and the exact error decomposition. Pure."""
    ids = sorted(ids)
    if not ids:
        return {"n": 0}
    p = [predictions[i]["expected_points"] for i in ids]
    a = [targets[i]["target_points"] for i in ids]
    chosen = sorted(ids, key=lambda i: (-predictions[i]["expected_points"], i))[:k]
    best = sorted(a, reverse=True)[:k]
    out = {"n": len(ids), "mae": mae(p, a), "rmse": rmse(p, a), "spearman": spearman(p, a),
           "bias": sum(x - y for x, y in zip(p, a)) / len(ids), "mean_predicted": sum(p) / len(ids), "mean_actual": sum(a) / len(ids),
           f"top{k}_points": sum(targets[i]["target_points"] for i in chosen), f"top{k}_best": sum(best),
           f"top{k}_capture": (sum(targets[i]["target_points"] for i in chosen) / sum(best)) if sum(best) > 0 else None,
           f"top{k}_did_not_appear": sum(1 for i in chosen if not targets[i]["appeared"])}
    probs = [predictions[i].get("appearance_probability") for i in ids]
    if all(q is not None for q in probs):
        labels = [bool(targets[i]["appeared"]) for i in ids]
        out["appearance_brier"] = sum((q - l) ** 2 for q, l in zip(probs, labels)) / len(ids)
        out["appearance_auc"] = _auc(probs, labels)
        out["mean_appearance_probability"] = sum(probs) / len(ids)
        out["observed_appearance_rate"] = sum(labels) / len(ids)
    out["decomposition"] = decompose_predictions(predictions, {i: (bool(targets[i]["appeared"]), targets[i]["target_points"]) for i in ids}, ids)
    appeared = [i for i in ids if targets[i]["appeared"]]
    if appeared:
        out["spearman_among_appeared"] = spearman([predictions[i]["expected_points"] for i in appeared],
                                                  [targets[i]["target_points"] for i in appeared])
    return out


def evaluate_predictions(models: Mapping[str, Mapping], targets: Mapping[int, Mapping], eligible: Iterable[int]) -> dict:
    """Own and common populations among players with a verified result; missing results are never zero."""
    eligible = list(eligible)
    groups = Counter(target_group(targets[i]) if i in targets else "missing_target" for i in eligible)
    valid = [i for i in eligible if i in targets and target_group(targets[i]) == "verified"]
    preds = {n: {r["player_id"]: r for r in m["predictions"] if not r["abstained"] and r["expected_points"] is not None
                 and math.isfinite(r["expected_points"])} for n, m in models.items()}
    common = [i for i in valid if all(i in p for p in preds.values())]
    return {"target_groups": dict(groups), "verified": len(valid), "common": len(common),
            "own": {n: {**individual_metrics(p, targets, [i for i in valid if i in p]), "coverage": sum(1 for i in valid if i in p) / len(valid) if valid else None}
                    for n, p in preds.items()},
            "common_metrics": {n: individual_metrics(p, targets, common) for n, p in preds.items()}}


def squad_payload(replay: Mapping[str, Any]) -> dict:
    """The replay in the shape `squad_evaluation.compare_squads` expects (positions/prices from the replay rows)."""
    return {"season_id": replay["season_id"], "round_id": replay["round_id"], "round_index": replay["round_index"],
            "population": {"eligible_rows": replay["population"]["eligible_rows"]},
            "models": {n: {"predictions": m["predictions"]} for n, m in replay["models"].items()}}


__all__ = ["SeasonReference", "build_reference", "load_season_reference", "reference_snapshot", "blank_availability",
           "strip_after", "load_replay_inputs", "replay_round", "individual_metrics", "evaluate_predictions", "squad_payload",
           "ReplayError", "SIMULATED_LEAD"]
