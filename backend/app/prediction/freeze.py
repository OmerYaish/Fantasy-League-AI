"""Prospective prediction freezes: predictions made before a Sport5 transfer deadline, stored immutably,
and evaluated only after the matchday is complete.

Freeze (before the deadline)
- The deadline is verified live (Sport5 Leagues/Get, read-only) and must not have passed; Sport5 times
  are Asia/Jerusalem. The round must be Sport5's current round and not started.
- Pool data comes from the latest append-only `pool_captures` document captured before the deadline,
  or, if none exists, from the round's legacy `player_snapshots` rows only if none was modified after
  its first capture. The rows used are embedded in the freeze with their SHA-256.
- Features for the round are built in memory with the pd_v1 builder (nothing is written; pd_v1 stays
  unchanged). Training rows are the stored pd_v1 rows of matchdays completed before the cutoff, through
  the backtest's own split, eligibility and integrity helpers (`_matchdays`, `_training`, `_eligible`).
- Models are the registered, fixed configurations. Retrospective-position experiments are refused.
- The artifact is canonical JSON: {"format", "payload", "payload_sha256"}. **payload_sha256** (SHA-256 of
  the canonical serialization of "payload") is the hash to record externally before the deadline; the
  file's own SHA-256 is also reported. Files are created exclusively (never overwritten) and listed in
  an append-only ledger next to them.

Evaluation (after the matchday): read-only; never re-runs a model. See `evaluate_freeze`.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from app.core.canonical import canonical_json, canonical_sha256, sha256_hex
from app.services.deadlines import RoundDeadline, from_mongo_utc, sport5_zone, to_sport5_naive
from app.services.prediction_dataset import build_dataset, load_inputs
from app.services.sport5_selection import SELECTION, Sport5Selection

NOT_SELECTABLE = "not_selectable_in_sport5"

from .backtest import (
    RESULT_DELAY,
    _eligible,
    _matchdays,
    _model_view,
    _training,
    check_feature_rows,
    check_training,
    input_fingerprint,
    load_backtest_inputs,
    target_group,
)
from .interface import freeze, row_key
from .metrics import mae, rmse, spearman
from .registry import MODELS

FREEZE_FORMAT = "fantasy-league-ai/prediction-freeze/v1"
DEFAULT_FREEZE_MODELS = ("wa_uefa_v1_1", "gb_v4", "gb_v4_two_stage", "event_v3")
POOL_FIELDS = ("team_id", "position_code", "price", "injured_status_code", "expelled_status_code",
               "missing_status_code", "official_points")
STRICT_POSITION_SOURCES = {"pool_snapshot_before_cutoff", "current_season_pool", "unknown"}
LEDGER = "freeze-ledger.jsonl"
TOP_KS = (5, 10, 11)
APP_ROOT = Path(__file__).resolve().parents[1]


class FreezeError(Exception):
    """A freeze or its evaluation cannot be made safely; nothing was written."""


# --- inputs -------------------------------------------------------------------------------------


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k if not isinstance(k, tuple) else ":".join(map(str, k))): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_jsonable(v) for v in value]
    if isinstance(value, float) and value != value:
        return None
    return value


def validate_models(names: Iterable[str]) -> list[str]:
    names = list(dict.fromkeys(names))
    for n in names:
        if n not in MODELS:
            raise FreezeError(f"unknown model {n!r}")
        if n.startswith("EXP_") or "exploratory" in type(MODELS[n]()).__name__.lower():
            raise FreezeError(f"{n} is an exploratory/retrospective model and cannot be frozen")
        if MODELS[n]().is_framework_dummy:
            raise FreezeError(f"{n} is a framework test dummy")
    return names


async def select_snapshot(repo, season_id: int, round_id: int, deadline: RoundDeadline) -> dict:
    """The pool rows to predict from: the latest valid append-only capture before the deadline, else the
    legacy per-player rows if they were never modified after their first capture."""
    captures = await repo.documents("pool_captures", {"season_id": season_id, "round_id": round_id})
    valid = []
    for c in captures:
        captured = from_mongo_utc(c["captured_at"])
        if captured < deadline.deadline and canonical_sha256(c["players"]) == c["rows_sha256"]:
            valid.append((captured, c))
    if valid:
        captured, c = max(valid, key=lambda x: (x[0], x[1]["capture_id"]))
        return {"kind": "pool_capture", "id": c["capture_id"], "captured_at": captured, "rows": c["players"],
                "rows_sha256": c["rows_sha256"]}
    legacy = await repo.documents("player_snapshots", {"season_id": season_id, "round_id": round_id})
    if not legacy:
        raise FreezeError(f"no pool snapshot for season {season_id} round {round_id}")
    modified = [d["player_id"] for d in legacy if d.get("synced_at") != d.get("first_synced_at")]
    if modified:
        raise FreezeError(f"legacy snapshot rows were rewritten after their first capture (e.g. {modified[:3]}); "
                          "their values cannot be trusted as pre-deadline")
    captured = max(from_mongo_utc(d["first_synced_at"]) for d in legacy)
    if captured >= deadline.deadline:
        raise FreezeError(f"legacy snapshot captured {captured.isoformat()} is not before the deadline")
    rows = sorted(({"player_id": d["player_id"], **{f: d.get(f) for f in POOL_FIELDS}} for d in legacy),
                  key=lambda r: r["player_id"])
    sha = canonical_sha256(rows)
    return {"kind": "legacy_player_snapshots", "id": f"player_snapshots:{season_id}:{round_id}:{sha[:16]}",
            "captured_at": captured, "rows": rows, "rows_sha256": sha}


def snapshot_rows_for_builder(snapshot: dict, season_id: int, round_id: int) -> list[dict]:
    """Snapshot rows on Sport5's naive local clock, the clock of the builder's kickoff cutoffs."""
    local = to_sport5_naive(snapshot["captured_at"])
    return [{"season_id": season_id, "round_id": round_id, **r, "first_synced_at": local} for r in snapshot["rows"]]


def code_fingerprint() -> dict:
    files = sorted(p for p in APP_ROOT.rglob("*.py") if "__pycache__" not in p.parts)
    h = hashlib.sha256()
    for p in files:
        h.update(str(p.relative_to(APP_ROOT)).encode())
        h.update(p.read_bytes())
    info = {"app_code_sha256": h.hexdigest(), "files": len(files)}
    try:
        root = APP_ROOT.parents[1]
        info["git_commit"] = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True,
                                            timeout=10).stdout.strip() or None
        status = subprocess.run(["git", "-C", str(root), "status", "--porcelain"], capture_output=True, text=True, timeout=10).stdout
        info["git_dirty"] = bool(status.strip())
        info["git_changed_paths"] = sorted(line[3:] for line in status.splitlines())
    except Exception as exc:  # git unavailable: the code hash still identifies the code
        info["git_error"] = type(exc).__name__
    return info


# --- freeze -------------------------------------------------------------------------------------


async def build_freeze(repo, season_id: int, round_index: int, model_names: Iterable[str], deadline: RoundDeadline,
                       now: datetime, deadline_source: dict) -> dict:
    """The freeze payload (nothing is written). `now` must be timezone-aware."""
    if now.tzinfo is None:
        raise FreezeError("the prediction time must be timezone-aware")
    names = validate_models(model_names)
    if deadline.passed(now):
        raise FreezeError(f"transfer deadline {deadline.deadline.isoformat()} has passed (now {now.astimezone(sport5_zone()).isoformat()})")
    ds_inputs = await load_inputs(repo)
    season = next((s for s in ds_inputs.seasons if s.season_id == season_id), None)
    rnd = next((r for r in season.rounds if r["index"] == round_index), None) if season else None
    if rnd is None:
        raise FreezeError(f"season {season_id} has no round index {round_index}")
    if (deadline.season_id, deadline.round_id) != (season_id, rnd["id"]):
        raise FreezeError(f"round {rnd['id']} is not Sport5's current round ({deadline.round_id}); its deadline is unverified")

    snapshot = await select_snapshot(repo, season_id, rnd["id"], deadline)
    if snapshot["captured_at"] >= deadline.deadline:
        raise FreezeError("the pool snapshot was not captured before the deadline")
    now_local = to_sport5_naive(now)
    bt = await load_backtest_inputs(repo)  # stored pd_v1: the historical base
    base_fingerprint = input_fingerprint(bt)
    target_cutoff = min(f["kickoff"] for f in ds_inputs.fixtures
                        if (f["season_id"], f["round_id"]) == (season_id, rnd["id"]) and f.get("kickoff") is not None)
    missing = completed_rounds_missing_targets(ds_inputs, bt, (season_id, rnd["id"]), min(target_cutoff, now_local))
    normalize_snapshot_times(ds_inputs)
    extension_snapshots = await use_round_captures(repo, ds_inputs, missing)
    ds_inputs.pool_snapshots = [s for s in ds_inputs.pool_snapshots if (s["season_id"], s["round_id"]) != (season_id, rnd["id"])]
    ds_inputs.pool_snapshots += snapshot_rows_for_builder(snapshot, season_id, rnd["id"])
    build = build_dataset(ds_inputs, now_local)  # in memory; raises on any source at or after a round's cutoff
    target_rows = [r for r in build.features if (r["season_id"], r["round_id"]) == (season_id, rnd["id"])]
    if not target_rows:
        raise FreezeError("no candidate rows for the round")

    extension = extend_training(bt, build, missing, target_cutoff)
    extension["snapshots"] = extension_snapshots
    bt.features = [f for f in bt.features if (f["season_id"], f["round_id"]) != (season_id, rnd["id"])] + target_rows
    mds = _matchdays(bt)
    md = next(m for m in mds if (m.ref.season_id, m.ref.round_id) == (season_id, rnd["id"]))
    if md.targets:
        raise FreezeError("the round already has results; it cannot be frozen prospectively")
    check_feature_rows(md.features, md.ref.cutoff_at, bt.dataset_version)
    eligible, excluded_counts = _eligible(md.features, bt.duplicate_identities)
    # New predictions cover only players selectable in the season's approved Sport5 selection snapshot
    # (app.services.sport5_selection), whatever its age; without a valid snapshot no freeze is made. UEFA
    # registration is not used. Training rows and earlier freezes are history and are not filtered.
    selection = Sport5Selection(season_id, await repo.document(SELECTION, {"season_id": season_id}))
    if not selection.available:
        raise FreezeError(f"no valid approved Sport5 selection for season {season_id} ({selection.problem}); "
                          "run the selection refresh: python -m app.player_selection")
    not_selectable = {r["player_id"] for r in eligible if not selection.is_selectable(r["player_id"])}
    if not_selectable:
        eligible = [r for r in eligible if r["player_id"] not in not_selectable]
        excluded_counts[NOT_SELECTABLE] += len(not_selectable)
    training = _training(mds, md, bt)
    check_training(training, md.ref)
    late = [m for m in training.matchdays if m.last_kickoff + RESULT_DELAY > now_local]
    if late:
        raise FreezeError(f"training matchdays not completed at prediction time: {late[:2]}")
    retro = [r["player_id"] for r in eligible if r.get("position_source") not in STRICT_POSITION_SOURCES]
    if retro:
        raise FreezeError(f"unexpected position sources (retrospective inputs) for players {retro[:5]}")
    eligible_ids = {r["player_id"] for r in eligible}
    excluded = [{"player_id": r["player_id"], "team_id": r["team_id"],
                 "reason": NOT_SELECTABLE if r["player_id"] in not_selectable
                 else "stale_pool_entry" if r.get("missing_status_code") == 2 else "duplicate_identity"}
                for r in md.features if r["player_id"] not in eligible_ids]

    view = freeze([_model_view(r) for r in eligible])
    models = {}
    for name in names:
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
                "event_components": {k2: e[k2] for k2 in ("components", "minutes", "goals", "assists",
                                                          "clean_sheet_60_probability", "goals_conceded") if k2 in e} or None,
            }))
        cfg = getattr(model, "config", None)
        block = {"name": name, "version": model.version, "description": model.description,
                 "config_fingerprint": getattr(cfg, "fingerprint", None),
                 "fit_summary": _jsonable(getattr(model, "fit_summary", None)),
                 "coverage": {"eligible": len(rows), "predicted": sum(not x["abstained"] for x in rows),
                              "abstentions": dict(Counter(x["abstention_reason"] or "unspecified" for x in rows if x["abstained"]))},
                 "predictions": rows}
        block["predictions_sha256"] = canonical_sha256(rows)
        models[name] = block

    zone = sport5_zone()
    payload = {
        "season_id": season_id, "round_id": rnd["id"], "round_index": round_index,
        "deadline": deadline.as_dict(), "deadline_verification": deadline_source,
        "cutoff_at": md.ref.cutoff_at.replace(tzinfo=zone).isoformat(),
        "predicted_at": now.astimezone(zone).isoformat(),
        "dataset": {"version": bt.dataset_version, "target_features": "built in memory with the pd_v1 builder; stored pd_v1 not modified",
                    "training_matchdays": [[m.season_id, m.round_index] for m in training.matchdays],
                    "training_targets": len(training.targets), "training_features": len(training.features),
                    "base_dataset_fingerprint": base_fingerprint,
                    "training_extension": extension,
                    "training_cutoff": md.ref.cutoff_at.replace(tzinfo=sport5_zone()).isoformat(),
                    "training_input_fingerprint": input_fingerprint(bt)},
        "snapshot": {"kind": snapshot["kind"], "id": snapshot["id"], "captured_at": snapshot["captured_at"].isoformat(),
                     "captured_at_local": snapshot["captured_at"].astimezone(zone).isoformat(),
                     "rows_sha256": snapshot["rows_sha256"], "rows": snapshot["rows"]},
        "population": {
            "feature_rows": len(md.features), "eligible": len(eligible), "excluded_counts": dict(excluded_counts),
            "excluded": sorted(excluded, key=lambda x: x["player_id"]),
            "eligible_rows": [_jsonable({
                "player_id": r["player_id"], "team_id": r["team_id"], "team_source": r.get("team_source"),
                "position_code": r.get("position_code"), "position_source": r.get("position_source"),
                "availability_source": r.get("availability_source"), "price": r.get("price"),
                "injured_status_code": r.get("injured_status_code"), "expelled_status_code": r.get("expelled_status_code"),
                "missing_status_code": r.get("missing_status_code"), "apps": r.get("apps"), "prev_apps": r.get("prev_apps"),
                "fixtures": [[f["fixture_id"], f["opponent_team_id"], f["is_home"]] for f in r.get("fixtures") or ()],
                "max_source_kickoff": r.get("max_source_kickoff"),
            }) for r in sorted(eligible, key=lambda x: x["player_id"])],
            "position_sources": dict(Counter(r.get("position_source") for r in eligible)),
            "selection": {"snapshot_id": selection.snapshot["snapshot_id"], "rule_version": selection.snapshot["rule_version"],
                          "statuses_sha256": selection.snapshot["statuses_sha256"],
                          "captured_at": selection.captured_at.isoformat(), "selectable": len(selection.snapshot["selectable_ids"])},
        },
        "models": models,
        "policy": {"strict": True, "retrospective_positions": "never used",
                   "configuration": "registered fixed configurations; refitted only on matchdays completed before the cutoff",
                   "prices": "recorded for reference only; not model inputs"},
        "code": code_fingerprint(),
    }
    payload["fingerprints"] = {
        "inputs_sha256": sha256_hex(input_fingerprint(bt) + snapshot["rows_sha256"]),
        "outputs_sha256": canonical_sha256({n: m["predictions_sha256"] for n, m in models.items()}),
    }
    return _jsonable(payload)


# --- training freshness ---------------------------------------------------------------------------


def normalize_snapshot_times(ds_inputs) -> None:
    """Stored snapshot timestamps are naive UTC (MongoDB); the builder compares them with naive Sport5
    (Israel) kickoffs, so they are converted to Sport5 local time first (in memory only)."""
    converted = []
    for s in ds_inputs.pool_snapshots:
        ts = s.get("first_synced_at")
        converted.append({**s, "first_synced_at": to_sport5_naive(from_mongo_utc(ts)) if isinstance(ts, datetime) else ts})
    ds_inputs.pool_snapshots = converted


def completed_rounds_missing_targets(ds_inputs, base, target: tuple[int, int], completed_by: datetime) -> list[tuple[int, int]]:
    """Rounds whose every fixture finished (last kickoff + result delay) by `completed_by` (the target
    round's cutoff or the prediction time, whichever is earlier) and that have no stored target rows."""
    stored = {(t["season_id"], t["round_id"]) for t in base.targets}
    by_round: dict[tuple[int, int], list[dict]] = {}
    for f in ds_inputs.fixtures:
        by_round.setdefault((f["season_id"], f["round_id"]), []).append(f)
    missing = []
    for key, fixtures in sorted(by_round.items()):
        if key == target or key in stored:
            continue
        if not all(f.get("is_finished") and f.get("kickoff") is not None for f in fixtures):
            continue
        if max(f["kickoff"] for f in fixtures) + RESULT_DELAY <= completed_by:
            missing.append(key)
    return missing


async def use_round_captures(repo, ds_inputs, rounds: list[tuple[int, int]]) -> dict:
    """For each extension round, use its latest valid append-only capture taken before that round's own
    recorded deadline (the snapshot a freeze of that round used); otherwise keep the legacy rows, which
    the builder accepts only when captured before the round's cutoff. Nothing current is substituted."""
    used = {}
    for season_id, round_id in rounds:
        captures = await repo.documents("pool_captures", {"season_id": season_id, "round_id": round_id})
        valid = [c for c in captures
                 if from_mongo_utc(c["captured_at"]) < from_mongo_utc(c["deadline"]) and canonical_sha256(c["players"]) == c["rows_sha256"]]
        if not valid:
            used[f"{season_id}:{round_id}"] = {"kind": "legacy_player_snapshots_before_round_cutoff"}
            continue
        c = max(valid, key=lambda x: (x["captured_at"], x["capture_id"]))
        snap = {"captured_at": from_mongo_utc(c["captured_at"]), "rows": c["players"]}
        ds_inputs.pool_snapshots = [s for s in ds_inputs.pool_snapshots if (s["season_id"], s["round_id"]) != (season_id, round_id)]
        ds_inputs.pool_snapshots += snapshot_rows_for_builder(snap, season_id, round_id)
        used[f"{season_id}:{round_id}"] = {"kind": "pool_capture", "id": c["capture_id"], "rows_sha256": c["rows_sha256"],
                                          "captured_at": snap["captured_at"].isoformat()}
    return used


def extend_training(base, build, rounds: list[tuple[int, int]], target_cutoff: datetime) -> dict:
    """Replace, in memory, the stored rows of `rounds` by the builder's rows for them (features built as of
    each round's own cutoff, targets with their quality labels). Stored pd_v1 is not modified."""
    keys = set(rounds)
    features = [r for r in build.features if (r["season_id"], r["round_id"]) in keys]
    targets = [t for t in build.targets if (t["season_id"], t["round_id"]) in keys]
    for r in features:
        src = r.get("max_source_kickoff")
        if r["cutoff_at"] >= target_cutoff or (src is not None and src >= r["cutoff_at"]):
            raise FreezeError(f"extension feature row {row_key(r)} is not strictly before its own cutoff")
    for collection in (features, targets):
        if len({row_key(x) for x in collection}) != len(collection):
            raise FreezeError("duplicate rows in the training extension")
    built_rounds = {(t["season_id"], t["round_id"]) for t in targets}
    if keys - built_rounds:
        raise FreezeError(f"completed rounds without any built target rows: {sorted(keys - built_rounds)}")
    base.features = [f for f in base.features if (f["season_id"], f["round_id"]) not in keys] + features
    base.targets = [t for t in base.targets if (t["season_id"], t["round_id"]) not in keys] + targets
    return {
        "policy": "completed rounds missing from stored pd_v1 are built in memory with the pd_v1 builder at their own cutoffs",
        "matchdays": [[s, next(t["round_index"] for t in targets if (t["season_id"], t["round_id"]) == (s, r))] for s, r in rounds],
        "round_ids": [[s, r] for s, r in rounds],
        "feature_rows": len(features), "target_rows": len(targets),
        "target_quality": dict(sorted(Counter(t["target_quality"] for t in targets).items())),
        "rows_sha256": canonical_sha256(sorted([[*row_key(t), t["target_quality"], t["target_points"]] for t in targets])) if targets else None,
    }


def write_freeze(payload: dict, out_dir: Path, allow_additional: bool = False) -> dict:
    """Create the artifact exclusively and append it to the ledger. Returns names and hashes."""
    out_dir.mkdir(parents=True, exist_ok=True)
    lock = out_dir / ".freeze.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise FreezeError(f"another freeze is in progress (lock {lock})") from exc
    try:
        ledger = out_dir / LEDGER
        existing = []
        if ledger.exists():
            existing = [canonical_loads(line) for line in ledger.read_text(encoding="utf-8").splitlines() if line.strip()]
        same_round = [e for e in existing if (e["season_id"], e["round_id"]) == (payload["season_id"], payload["round_id"])]
        if same_round and not allow_additional:
            raise FreezeError(f"round already frozen ({same_round[0]['file']}); pass --allow-additional to add another "
                              "(all freezes of a round stay listed in the ledger)")
        payload_sha = canonical_sha256(payload)
        document = {"format": FREEZE_FORMAT, "payload": payload, "payload_sha256": payload_sha}
        text = canonical_json(document) + "\n"
        stamp = datetime.fromisoformat(payload["predicted_at"]).astimezone(sport5_zone()).strftime("%Y%m%dT%H%M%S%z")
        path = out_dir / f"freeze_s{payload['season_id']}_r{payload['round_index']}_{stamp}_{payload_sha[:12]}.json"
        with open(path, "x", encoding="utf-8", newline="\n") as fh:  # never overwrites
            fh.write(text)
        file_sha = sha256_hex(path.read_bytes())
        entry = {"file": path.name, "season_id": payload["season_id"], "round_id": payload["round_id"],
                 "round_index": payload["round_index"], "predicted_at": payload["predicted_at"],
                 "payload_sha256": payload_sha, "file_sha256": file_sha, "models": sorted(payload["models"])}
        with open(ledger, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(canonical_json(entry) + "\n")
        return {"path": str(path), "payload_sha256": payload_sha, "file_sha256": file_sha,
                "earlier_freezes_of_round": len(same_round)}
    finally:
        os.close(fd)
        lock.unlink(missing_ok=True)


def canonical_loads(text: str) -> Any:
    import json
    return json.loads(text)


def load_freeze(path: Path, expected_payload_sha: str | None = None) -> dict:
    document = canonical_loads(Path(path).read_text(encoding="utf-8"))
    if document.get("format") != FREEZE_FORMAT:
        raise FreezeError(f"not a prediction freeze ({document.get('format')!r})")
    actual = canonical_sha256(document["payload"])
    if actual != document.get("payload_sha256"):
        raise FreezeError("payload hash mismatch: the freeze was modified after it was written")
    if expected_payload_sha and expected_payload_sha != actual:
        raise FreezeError("payload hash differs from the externally recorded hash")
    for name, block in document["payload"]["models"].items():
        if canonical_sha256(block["predictions"]) != block["predictions_sha256"]:
            raise FreezeError(f"{name}: prediction block hash mismatch")
    if canonical_sha256(document["payload"]["snapshot"]["rows"]) != document["payload"]["snapshot"]["rows_sha256"]:
        raise FreezeError("snapshot rows hash mismatch")
    return document


# --- evaluation --------------------------------------------------------------------------------


def _topk(rows: list[tuple[int, float, float]], best_pool: list[float], k: int) -> dict | None:
    """rows: (player, predicted, actual) of one model; best_pool: actual points of the whole valid population."""
    if len(best_pool) < k or len(rows) < k:
        return None
    chosen = sorted(rows, key=lambda r: (-r[1], r[0]))[:k]
    best = sorted(best_pool, reverse=True)[:k]
    got = sum(r[2] for r in chosen)
    return {"k": k, "points": got, "best_points": sum(best), "regret": sum(best) - got,
            "capture": got / sum(best) if sum(best) > 0 else None, "precision": sum(r[2] >= best[-1] for r in chosen) / k}


def _metrics(rows: list[tuple[int, float, float]], best_pool: list[float], eligible: int) -> dict:
    p, a = [r[1] for r in rows], [r[2] for r in rows]
    out = {"n": len(rows), "coverage": len(rows) / eligible if eligible else None, "mae": mae(p, a), "rmse": rmse(p, a),
           "spearman": spearman(p, a)}
    for k in TOP_KS:
        out[f"top{k}"] = _topk(rows, best_pool, k)
    return out


async def frozen_round_targets(repo, payload: dict, now: datetime) -> dict[int, dict]:
    """Verified results of a frozen round, keyed by player: checks that the freeze and its snapshot predate the
    deadline and that every fixture of the round finished, then builds the round's targets in memory with the
    frozen pre-deadline snapshot (nothing is written; pd_v1 is untouched)."""
    season_id, round_id = payload["season_id"], payload["round_id"]
    deadline = datetime.fromisoformat(payload["deadline"]["deadline"])
    if datetime.fromisoformat(payload["predicted_at"]) >= deadline:
        raise FreezeError("the freeze was made at or after the deadline")
    if datetime.fromisoformat(payload["snapshot"]["captured_at"]) >= deadline:
        raise FreezeError("the frozen snapshot was captured at or after the deadline")
    fixtures = await repo.documents("fixtures", {"season_id": season_id, "round_id": round_id})
    if not fixtures or not all(f.get("is_finished") for f in fixtures):
        raise FreezeError("the matchday is not complete in the database (run the post-matchday sync first)")
    last = max(f["kickoff"] for f in fixtures)
    if to_sport5_naive(now) < last + RESULT_DELAY:
        raise FreezeError("the matchday's last fixture has not finished yet")
    ds_inputs = await load_inputs(repo)
    ds_inputs.pool_snapshots = [s for s in ds_inputs.pool_snapshots if (s["season_id"], s["round_id"]) != (season_id, round_id)]
    snapshot = {"captured_at": datetime.fromisoformat(payload["snapshot"]["captured_at"]), "rows": payload["snapshot"]["rows"]}
    ds_inputs.pool_snapshots += snapshot_rows_for_builder(snapshot, season_id, round_id)
    build = build_dataset(ds_inputs, to_sport5_naive(now))  # in memory; only targets are used
    return {t["player_id"]: t for t in build.targets if (t["season_id"], t["round_id"]) == (season_id, round_id)}


async def evaluate_freeze(repo, document: dict, now: datetime, allow_version_mismatch: bool = False) -> dict:
    """Score a freeze against the completed matchday. Read-only; never regenerates predictions."""
    payload = document["payload"]
    season_id, round_id = payload["season_id"], payload["round_id"]
    problems = []
    for name, block in payload["models"].items():
        current = MODELS[name]().version if name in MODELS else None
        if current != block["version"]:
            problems.append(f"{name}: frozen {block['version']} vs registered {current}")
    if problems and not allow_version_mismatch:
        raise FreezeError("model versions differ from the freeze: " + "; ".join(problems))
    targets = await frozen_round_targets(repo, payload, now)

    eligible = [r["player_id"] for r in payload["population"]["eligible_rows"]]
    eligible_set = set(eligible)
    excluded_reason = {e["player_id"]: e["reason"] for e in payload["population"]["excluded"]}
    groups = {pid: target_group(targets[pid]) if pid in targets else "missing_target" for pid in eligible}
    outside = [{"player_id": pid, "minutes": t.get("minutes"), "target_points": t.get("target_points"),
                "reason": f"excluded_at_freeze:{excluded_reason[pid]}" if pid in excluded_reason else "not_in_frozen_population"}
               for pid, t in sorted(targets.items()) if t.get("appeared") and pid not in eligible_set]
    preds = {name: {r["player_id"]: r["expected_points"] for r in block["predictions"]} for name, block in payload["models"].items()}

    results = {}
    for g in ("verified", "historical_rules_unverified"):
        valid = [pid for pid in eligible if groups[pid] == g]
        if not valid:
            continue
        best_pool = [targets[pid]["target_points"] for pid in valid]
        per_model = {}
        for name, pm in preds.items():
            rows = [(pid, pm[pid], targets[pid]["target_points"]) for pid in valid if pm.get(pid) is not None]
            per_model[name] = _metrics(rows, best_pool, len(valid))
        common_ids = [pid for pid in valid if all(pm.get(pid) is not None for pm in preds.values())]
        common = {name: _metrics([(pid, pm[pid], targets[pid]["target_points"]) for pid in common_ids],
                                 [targets[pid]["target_points"] for pid in common_ids], len(common_ids))
                  for name, pm in preds.items()}
        results[g] = {"eligible_with_valid_target": len(valid), "own_predictions": per_model,
                      "common_population": {"n": len(common_ids), "metrics": common}}
    return _jsonable({
        "report_type": "frozen_prediction_evaluation", "freeze_payload_sha256": document["payload_sha256"],
        "season_id": season_id, "round_id": round_id, "round_index": payload["round_index"],
        "evaluated_at": now.astimezone(sport5_zone()).isoformat(), "version_problems": problems,
        "population": {"eligible": len(eligible), "target_groups": dict(Counter(groups.values())),
                       "appeared_outside_frozen_population": outside},
        "results": results,
        "note": "predictions are read from the freeze; no model was re-run",
    })
