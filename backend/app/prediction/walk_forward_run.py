"""Season-12 MD1-MD6 walk-forward run (docs/season12-walk-forward-backtest.md).

Usage (from backend/): python -m app.prediction.walk_forward_run OUT_DIR FREEZES_DIR

Read-only on MongoDB. Creates OUT_DIR (must not exist) and writes JSON there with exclusive creation; the freezes in
FREEZES_DIR are only read. Outputs contain Sport5 data: keep them private (git-ignored)."""
import asyncio, json, os, random, sys, time
from collections import Counter
from datetime import datetime, UTC
from app.core.config import settings
from app.core.database import create_client
from app.repositories.fantasy import FantasyRepository
from app.prediction import walk_forward as wf
from app.prediction.freeze import frozen_round_targets, _jsonable
from app.prediction.squad_evaluation import compare_squads, frozen_pool, valid_predictions, _candidates
from app.prediction.squad_optimizer import resolve_round_rules, optimize_squad
from app.prediction.registry import MODELS

OUT = sys.argv[1] if len(sys.argv) > 1 else None
FZ = os.path.join(sys.argv[2], "") if len(sys.argv) > 2 else None
FREEZES = {289: "freeze_s12_r5_20261124T100643+0200_74c96a09548b.json", 290: "freeze_s12_r6_20261208T111514+0200_8666a422fb64.json"}
MODELS4 = ["wa_uefa_v1_1", "gb_v4", "gb_v4_two_stage", "event_v3"]
ROUNDS = [285, 286, 287, 288, 289, 290]

def save(name, obj):
    path = os.path.join(OUT, name)
    with open(path, "x", encoding="utf-8") as f:  # exclusive: never overwrite
        json.dump(_jsonable(obj), f, ensure_ascii=False, indent=1, sort_keys=True, default=str)

def categories(targets, ids):
    c = Counter()
    for i in ids:
        t = targets.get(i)
        if t is None: c["no_target_row(did_not_appear_no_record)"] += 1
        elif t.get("target_points") is None or t["target_quality"] in ("unavailable", "provisional_assumed_position"): c["missing_or_unreliable"] += 1
        elif not t["appeared"]: c["did_not_appear"] += 1
        elif t["target_points"] == 0: c["appeared_zero"] += 1
        else: c["appeared_with_points"] += 1
    return dict(c)

def order_check(payload, rules):
    pool, _ = frozen_pool(payload); out = {}
    for name, block in payload["models"].items():
        preds = valid_predictions(block); ids = set(pool) & set(preds)
        cands = _candidates(pool, preds, ids)
        a = optimize_squad(cands, rules).player_ids()
        for seed in (1, 2):
            sh = list(cands); random.Random(seed).shuffle(sh)
            b = optimize_squad(sh, rules).player_ids()
            if sorted(a) != sorted(b): out[name] = False; break
        else: out[name] = True
    return out

async def main():
    if not OUT or not FZ:
        raise SystemExit(__doc__)
    os.makedirs(OUT, exist_ok=False)
    c = create_client(settings); db = c[settings.mongodb_database]; repo = FantasyRepository(db)
    now = datetime.now(UTC)
    ref = await wf.load_season_reference(repo, 12)
    players = await repo.players_by_id(12, sorted(ref.rows)); teams = await repo.teams(12)
    names = {pid: p.name for pid, p in players.items()}; clubs = {t.id: t.name for t in teams}
    save("player_reference.json", {"selection_snapshot": ref.selection_snapshot_id, "sources": ref.sources, "warnings": ref.warnings,
         "conflicts": ref.conflicts, "earliest_source_at": ref.earliest_source_at.isoformat(),
         "rows": [{**r, "name": names.get(r["player_id"]), "club": clubs.get(r["team_id"])} for r in ref.table()]})
    print("reference", len(ref.rows), ref.warnings)
    season = await repo.document("seasons", {"id": 12})
    budget = ((season or {}).get("rules") or {}).get("starting_budget")
    t0 = time.time(); inputs = await wf.load_replay_inputs(repo); print("inputs", round(time.time() - t0))
    completeness = {}
    for rid in ROUNDS:
        fx = await repo.documents("fixtures", {"season_id": 12, "round_id": rid})
        completeness[rid] = {"fixtures": len(fx), "finished": sum(bool(f.get("is_finished")) for f in fx)}
    summary = {"generated_at": now.isoformat(), "budget": budget, "rounds": {}}
    for rid in ROUNDS:
        t0 = time.time()
        rules = resolve_round_rules(12, rid, budget)
        rep = await wf.replay_round(repo, inputs, 12, rid, MODELS4, reference=ref)
        targets = rep.pop("_targets")
        elig = [r["player_id"] for r in rep["population"]["eligible_rows"]]
        ev = wf.evaluate_predictions(rep["models"], targets, elig)
        payload = wf.squad_payload(rep)
        sq = compare_squads(payload, targets, rules, names, clubs)
        oc = order_check(payload, rules)
        quality = dict(Counter(t["target_quality"] for t in targets.values()))
        completeness[rid].update(target_rows=len(targets), target_quality=quality, appeared=sum(bool(t["appeared"]) for t in targets.values()),
                                 eligible_categories=categories(targets, elig),
                                 appeared_outside_population=sum(1 for p, t in targets.items() if t["appeared"] and p not in set(elig)))
        label = "reference_replay" if rid < 289 else "retrospective_reference_replay"
        save(f"r{rid}_{label}_predictions.json", rep)
        save(f"r{rid}_results.json", {str(p): {k: t.get(k) for k in ("appeared", "target_points", "target_quality", "minutes")} for p, t in targets.items()})
        save(f"r{rid}_{label}_metrics.json", ev)
        save(f"r{rid}_{label}_squads.json", {**sq, "order_independent": oc})
        summary["rounds"][rid] = {"label": label, "eligible": len(elig), "coverage": {n: m["coverage"] for n, m in rep["models"].items()},
                                  "training": {k: rep["training"][k] for k in ("matchdays", "targets", "removed_later_rounds")},
                                  "order_independent": oc,
                                  "squads_common": {n: m.get("actual_bonus_free_squad_points") for n, m in sq["populations"]["common"]["models"].items()},
                                  "squads_own": {n: m.get("actual_bonus_free_squad_points") for n, m in sq["populations"]["own"]["models"].items()},
                                  "hindsight_common": sq["hindsight_squads"]["common"]["score"]["actual_bonus_free_squad_points"],
                                  "hindsight_exact": sq["hindsight_squads"]["common"]["exact"]}
        print(rid, label, round(time.time() - t0), summary["rounds"][rid]["squads_common"], summary["rounds"][rid]["hindsight_common"], oc)
    for rid, fn in FREEZES.items():
        doc = json.load(open(FZ + fn, encoding="utf-8")); pl = doc["payload"]
        rules = resolve_round_rules(12, rid, budget)
        targets = await frozen_round_targets(repo, pl, now)
        elig = [r["player_id"] for r in pl["population"]["eligible_rows"]]
        ev = wf.evaluate_predictions(pl["models"], targets, elig)
        sq = compare_squads(pl, targets, rules, names, clubs)
        oc = order_check(pl, rules)
        same = all((targets[p]["appeared"], targets[p]["target_points"]) == (r2["appeared"], r2["target_points"]) for p, r2 in json.load(open(os.path.join(OUT, f"r{rid}_results.json"), encoding="utf-8")).items() for p in [int(p)] if p in targets)
        print(rid, "freeze targets agree with reference-replay targets:", same)
        save(f"r{rid}_original_freeze_metrics.json", {**ev, "freeze_payload_sha256": doc["payload_sha256"]})
        save(f"r{rid}_original_freeze_squads.json", {**sq, "order_independent": oc, "freeze_payload_sha256": doc["payload_sha256"]})
        summary["rounds"][f"{rid}_freeze"] = {"label": "original_freeze", "eligible": len(elig),
            "squads_common": {n: m.get("actual_bonus_free_squad_points") for n, m in sq["populations"]["common"]["models"].items()},
            "squads_own": {n: m.get("actual_bonus_free_squad_points") for n, m in sq["populations"]["own"]["models"].items()},
            "hindsight_common": sq["hindsight_squads"]["common"]["score"]["actual_bonus_free_squad_points"],
            "hindsight_exact": sq["hindsight_squads"]["common"]["exact"], "order_independent": oc,
            "eligible_categories": categories(targets, elig)}
        print(rid, "freeze", summary["rounds"][f"{rid}_freeze"]["squads_common"], summary["rounds"][f"{rid}_freeze"]["hindsight_common"])
    summary["completeness"] = completeness
    summary["model_versions"] = {n: MODELS[n]().version for n in MODELS4}
    save("summary.json", summary)
    await c.close()
if __name__ == "__main__":
    asyncio.run(main())
