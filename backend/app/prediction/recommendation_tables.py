"""Per-player pre-deadline prediction tables for the recommendation benchmark (research only).

docs/player-recommendation-benchmark.md. Imported by nothing in the application. Command (from backend/):

    python -m app.prediction.recommendation_tables WALK_FORWARD_DIR FREEZES_DIR OUT_DIR

For every season-12 round MD1-MD6 it writes, per player, the expected points of every compared model and the
pre-cutoff feature row the models saw:

* original models (gb_v4, gb_v4_two_stage, event_v3, wa_uefa_v1_1): the stored predictions, unchanged - the
  reference walk-forward replays for MD1-MD4 and the original frozen predictions for MD5-MD6 (hash-verified);
* corrected / experimental models (GB+L, TS+L, TS+L+F, event_v4_research): regenerated in the same replay through
  their existing versioned research classes (final_feature_evaluation.ResearchGB, event_v4_research), never
  retrained differently or retuned. MD5-MD6 use capture mode (the freezes' own snapshot, population and
  availability). The same replay refits the original GB/Two-Stage/Event models and the run stops unless they
  reproduce the stored predictions exactly.

Read-only database access; nothing is written to MongoDB.
"""
from __future__ import annotations

import json
import os
import sys

from .ensemble_experiment import FREEZES, MD, ROUNDS, verify_freeze
from .event_v4_research import EXPERIMENTAL as EVENT_V4, VERIFIED_SCORING_SEASONS, EventRecoveredGoals, recovered_goal_table
from .final_feature_evaluation import ResearchGB, variant_name

CAPTURE_ROUNDS = (289, 290)
ORIGINAL = ("gb_v4", "gb_v4_two_stage", "event_v3")
STORED_ONLY = ("wa_uefa_v1_1",)
CORRECTED = {
    "gb_v4+L": ("gb_v4", "historical_labels_v1", None),
    "gb_v4_two_stage+L": ("gb_v4_two_stage", "historical_labels_v1", None),
    "gb_v4_two_stage+L+F": ("gb_v4_two_stage", "historical_labels_v1", "verified_points_features_v1"),
}
FEATURE_FIELDS_SKIP = ("fixtures", "provenance")


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _scalars(row) -> dict:
    return {k: v for k, v in row.items() if k not in FEATURE_FIELDS_SKIP
            and (v is None or isinstance(v, (int, float, str, bool)))}


async def build(wf_dir: str, fz_dir: str, log=print) -> dict:
    from app.core.config import settings
    from app.core.database import create_client
    from app.repositories.fantasy import FantasyRepository
    from . import walk_forward as wf
    from .registry import MODELS

    db = create_client(settings)[settings.mongodb_database]
    repo = FantasyRepository(db)
    reference = await wf.load_season_reference(repo, 12)
    inputs = await wf.load_replay_inputs(repo)
    recovered = recovered_goal_table([a async for a in db.player_match_stats.find(
        {"season_id": {"$in": sorted(VERIFIED_SCORING_SEASONS)}}, {"_id": 0})])
    rows_seen: dict[int, dict] = {}

    def capture_rows(make):
        def build_model():
            model = make()
            predict = model.predict

            def predict_and_keep(rows):
                for r in rows:
                    rows_seen[r["player_id"]] = _scalars(r)
                return predict(rows)
            model.predict = predict_and_keep
            return model
        return build_model

    makers = {"gb_v4": capture_rows(MODELS["gb_v4"]), "gb_v4_two_stage": MODELS["gb_v4_two_stage"],
              "event_v3": MODELS["event_v3"],
              **{n: (lambda b, lp, fp: (lambda: ResearchGB(b, lp, fp)))(*cfg) for n, cfg in CORRECTED.items()},
              EVENT_V4: lambda: EventRecoveredGoals(recovered)}
    research_names = {n: variant_name(*cfg) for n, cfg in CORRECTED.items()}
    saved = {k: MODELS.get(k) for k in makers}
    out = {"rounds": {}, "models": [*ORIGINAL, *CORRECTED, EVENT_V4, *STORED_ONLY]}
    try:
        for k, make in makers.items():  # in-process only; the registry module is not changed
            MODELS[k] = make
        for rid in ROUNDS:
            rows_seen.clear()
            if rid in CAPTURE_ROUNDS:
                fname, sha = FREEZES[rid]
                payload = verify_freeze(_load(os.path.join(fz_dir, fname)), sha)
                rep = await wf.replay_round(repo, inputs, 12, rid, list(makers), frozen_snapshot=payload["snapshot"],
                                            frozen_population=[r["player_id"] for r in payload["population"]["eligible_rows"]])
                stored, source = payload["models"], "original_freeze"
            else:
                rep = await wf.replay_round(repo, inputs, 12, rid, list(makers), reference=reference)
                stored = _load(os.path.join(wf_dir, f"r{rid}_reference_replay_predictions.json"))["models"]
                source = "reference_walk_forward_replay"
            rep.pop("_targets", None)

            def table(models, m):
                return {p["player_id"]: p["expected_points"] for p in models[m]["predictions"]
                        if not p["abstained"] and p["expected_points"] is not None}
            preds = {m: table(stored, m) for m in (*ORIGINAL, *STORED_ONLY)}
            for m in ORIGINAL:
                if table(rep["models"], m) != preds[m]:
                    raise ValueError(f"{m} does not reproduce the stored predictions in round {rid}")
            for m in (*CORRECTED, EVENT_V4):
                preds[m] = table(rep["models"], m)
            out["rounds"][str(rid)] = {
                "md": MD[rid], "original_source": source, "replay_mode": rep["mode"], "originals_reproduced": True,
                "research_class_names": research_names,
                "predictions": {m: {str(i): v for i, v in p.items()} for m, p in preds.items()},
                "features": {str(i): r for i, r in rows_seen.items()},
            }
            log(f"MD{MD[rid]} {source} " + " ".join(f"{m}={len(p)}" for m, p in preds.items()))
    finally:
        for k, v in saved.items():
            if v is None:
                MODELS.pop(k, None)
            else:
                MODELS[k] = v
    return out


def main(argv: list[str]) -> None:
    import asyncio
    if len(argv) != 3:
        raise SystemExit(__doc__)
    wf_dir, fz_dir, out_dir = argv
    report = asyncio.run(build(wf_dir, fz_dir, log=lambda m: print(m, flush=True)))
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "prediction_tables.json"), "x", encoding="utf-8") as f:
        json.dump(report, f, sort_keys=True, default=str)
    print("wrote prediction_tables.json")


if __name__ == "__main__":
    main(sys.argv[1:])
