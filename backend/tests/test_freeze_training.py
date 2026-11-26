"""Training-data freshness for prospective freezes: completed rounds missing from stored pd_v1 are
built in memory at their own cutoffs, without touching pd_v1 or leaking later information."""
import copy
import json
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.core.canonical import canonical_json, canonical_sha256
from app.prediction import freeze as fz
from app.prediction.backtest import BacktestInputs, load_backtest_inputs, run_backtest
from app.prediction.registry import MODELS
from app.repositories.fantasy import FantasyRepository
from app.services.prediction_dataset import load_inputs
from tests.test_freeze import (
    CAPTURED, DEADLINE_LOCAL, FREEZE_MODELS, K2, K3, NOW, R1, R2, R3, S, appearance, freeze_payload, make_db, run, utc,
)

STALE = {"stale_marker": True}


def missing_round_db(**kw):
    """Like the real project: round 2 completed, stored pd_v1 has its features (an older build) but no targets."""
    db = make_db(capture_at=CAPTURED, stored_feature_rounds=(R1, R2, R3), stored_target_rounds=(R1,), **kw)
    for d in db.prediction_features.docs:
        if d["round_id"] == R2:
            d.update(STALE)
    return db


def pd_snapshot(db):
    return copy.deepcopy((db.prediction_features.docs, db.prediction_targets.docs))


class TrainingExtensionFreezeTest(unittest.TestCase):
    def test_completed_round_missing_from_pd_v1_is_added_and_matches_a_fully_stored_dataset(self):
        missing, full = missing_round_db(), make_db(capture_at=CAPTURED)
        before = pd_snapshot(missing)
        a, b = freeze_payload(missing), freeze_payload(full)
        ext = a["dataset"]["training_extension"]
        self.assertEqual((ext["matchdays"], ext["round_ids"]), ([[S, 2]], [[S, R2]]))
        stored_r2 = [t for t in full.prediction_targets.docs if t["round_id"] == R2]
        self.assertEqual(ext["target_rows"], len(stored_r2))
        self.assertEqual(ext["target_quality"], dict(sorted({q: sum(t["target_quality"] == q for t in stored_r2)
                                                             for q in {t["target_quality"] for t in stored_r2}}.items())))
        self.assertEqual(a["dataset"]["training_targets"], b["dataset"]["training_targets"])
        self.assertEqual(a["dataset"]["training_matchdays"], [[S, 1], [S, 2]])
        self.assertEqual(b["dataset"]["training_extension"]["matchdays"], [])  # nothing to add when pd_v1 is complete
        # The in-memory extension reproduces what a complete pd_v1 would train on: identical predictions.
        self.assertEqual(a["fingerprints"]["outputs_sha256"], b["fingerprints"]["outputs_sha256"])
        self.assertEqual(pd_snapshot(missing), before)  # pd_v1 collections untouched

    def test_extended_training_is_deterministic_and_documented(self):
        db = missing_round_db()
        a, b = freeze_payload(db), freeze_payload(db)
        self.assertEqual(canonical_sha256(a), canonical_sha256(b))
        d = a["dataset"]
        for key in ("base_dataset_fingerprint", "training_input_fingerprint", "training_cutoff", "training_extension"):
            self.assertIsNotNone(d[key], key)
        self.assertNotEqual(d["base_dataset_fingerprint"], d["training_input_fingerprint"])
        self.assertEqual(d["training_extension"]["snapshots"], {f"{S}:{R2}": {"kind": "legacy_player_snapshots_before_round_cutoff"}})

    def test_target_round_outcomes_never_enter_training(self):
        db = missing_round_db()
        for f in db.fixtures.docs:  # the target round's first fixture has already finished
            if f["id"] == 5:
                f.update(is_finished=True, team_a_goals=3, team_b_goals=0)
        db.player_match_stats.docs.append({"_id": 9001, **appearance(10, 5, R3, 1, points=15)})
        p = freeze_payload(db)
        self.assertEqual(p["dataset"]["training_extension"]["round_ids"], [[S, R2]])
        self.assertNotIn([S, 3], p["dataset"]["training_matchdays"])
        row = next(r for r in p["population"]["eligible_rows"] if r["player_id"] == 10)
        self.assertEqual(row["apps"], 2)  # the round-3 appearance (at the cutoff) is not history

    def test_round_not_completed_by_prediction_time_is_refused_not_added(self):
        db = missing_round_db()
        early = utc(K2 + timedelta(hours=2))  # round 2 is still being played at prediction time
        with self.assertRaisesRegex(fz.FreezeError, "not completed at prediction time"):
            run(fz.build_freeze(FantasyRepository(db), S, 3, FREEZE_MODELS, fz_deadline(), early, {"source": "test"}))
        self.assertEqual(fz.completed_rounds_missing_targets(run(load_inputs(FantasyRepository(db))),
                                                             run(load_backtest_inputs(FantasyRepository(db))),
                                                             (S, R3), K2 + timedelta(hours=2)), [])

    def test_post_cutoff_snapshots_and_current_records_do_not_leak_into_extension_rows(self):
        clean = freeze_payload(missing_round_db())
        db = missing_round_db()
        # current player record changed after the fact (position, team, injury)
        db.players.docs[0].update(position_code=1, team_id=4, injured_status_code=1)
        # a round-2 legacy snapshot row and a pool capture, both taken after round 2 began
        late = utc(K2 + timedelta(hours=1)).replace(tzinfo=None)
        db.player_snapshots.docs.append({"_id": 777, "season_id": S, "round_id": R2, "player_id": 10, "team_id": 4,
                                         "position_code": 1, "price": 9.0, "injured_status_code": 1, "expelled_status_code": 0,
                                         "missing_status_code": 0, "official_points": 0, "first_synced_at": late, "synced_at": late})
        rows = [{"player_id": 10, "team_id": 4, "position_code": 1, "price": 9.0, "injured_status_code": 1,
                 "expelled_status_code": 0, "missing_status_code": 0, "official_points": 0}]
        db.pool_captures.docs.append({"_id": 2, "capture_id": "late", "season_id": S, "round_id": R2, "captured_at": late,
                                      "deadline": utc(K2 - timedelta(minutes=30)).replace(tzinfo=None),
                                      "players": rows, "rows_sha256": canonical_sha256(rows)})
        p = freeze_payload(db)
        self.assertEqual(p["dataset"]["training_extension"]["snapshots"][f"{S}:{R2}"]["kind"],
                         "legacy_player_snapshots_before_round_cutoff")
        self.assertEqual(p["fingerprints"]["outputs_sha256"], clean["fingerprints"]["outputs_sha256"])

    def test_snapshot_capture_before_the_round_deadline_is_used_for_its_features(self):
        db = missing_round_db()
        captured = utc(K2 - timedelta(days=1)).replace(tzinfo=None)
        rows = sorted([{"player_id": pid, "team_id": team, "position_code": 3, "price": 5.0, "injured_status_code": 0,
                        "expelled_status_code": 0, "missing_status_code": 0, "official_points": 0}
                       for team, pids in ((1, (10, 11)), (2, (20, 21)), (3, (30, 31)), (4, (40, 41))) for pid in pids],
                      key=lambda r: r["player_id"])
        db.pool_captures.docs.append({"_id": 3, "capture_id": "r2cap", "season_id": S, "round_id": R2, "captured_at": captured,
                                      "deadline": utc(K2 - timedelta(minutes=30)).replace(tzinfo=None),
                                      "players": rows, "rows_sha256": canonical_sha256(rows)})
        p = freeze_payload(db)
        self.assertEqual(p["dataset"]["training_extension"]["snapshots"][f"{S}:{R2}"]["id"], "r2cap")


class ExtendTrainingUnitTest(unittest.TestCase):
    def rows(self):
        cutoff = datetime(2026, 9, 15, 19, 45)
        feats = [{"season_id": S, "round_id": R2, "round_index": 2, "player_id": p, "cutoff_at": cutoff,
                  "max_source_kickoff": cutoff - timedelta(days=7)} for p in (1, 2, 3)]
        targets = [{"season_id": S, "round_id": R2, "round_index": 2, "player_id": 1, "target_points": 4, "target_quality": "official"},
                   {"season_id": S, "round_id": R2, "round_index": 2, "player_id": 2, "target_points": None, "target_quality": "unavailable"}]
        base = SimpleNamespace(features=[{"season_id": S, "round_id": R2, "player_id": 1, **STALE},
                                         {"season_id": S, "round_id": R1, "player_id": 1}],
                               targets=[{"season_id": S, "round_id": R1, "player_id": 1}])
        return base, SimpleNamespace(features=feats, targets=targets), cutoff

    def test_replaces_stale_rows_without_duplicates_and_keeps_missing_targets_missing(self):
        base, build, cutoff = self.rows()
        ext = fz.extend_training(base, build, [(S, R2)], cutoff + timedelta(days=7))
        keys = [(r["season_id"], r["round_id"], r["player_id"]) for r in base.features]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertFalse(any(r.get("stale_marker") for r in base.features))
        r2_targets = {t["player_id"]: t for t in base.targets if t["round_id"] == R2}
        self.assertEqual(set(r2_targets), {1, 2})  # player 3 has no target row: none is invented
        self.assertIsNone(r2_targets[2]["target_points"])  # unavailable stays unavailable, never zero
        self.assertEqual(ext["target_quality"], {"official": 1, "unavailable": 1})
        self.assertEqual((ext["feature_rows"], ext["target_rows"]), (3, 2))

    def test_rejects_rows_at_or_after_their_cutoff_and_duplicates(self):
        base, build, cutoff = self.rows()
        build.features[0]["max_source_kickoff"] = cutoff
        with self.assertRaisesRegex(fz.FreezeError, "before its own cutoff"):
            fz.extend_training(base, build, [(S, R2)], cutoff + timedelta(days=7))
        base, build, cutoff = self.rows()
        with self.assertRaisesRegex(fz.FreezeError, "before its own cutoff"):
            fz.extend_training(base, build, [(S, R2)], cutoff)  # not before the target round
        base, build, cutoff = self.rows()
        build.targets.append(dict(build.targets[0]))
        with self.assertRaisesRegex(fz.FreezeError, "duplicate"):
            fz.extend_training(base, build, [(S, R2)], cutoff + timedelta(days=7))

    def test_snapshot_times_are_compared_on_the_sport5_clock(self):
        inputs = SimpleNamespace(pool_snapshots=[{"first_synced_at": datetime(2026, 11, 24, 17, 15)}])  # naive UTC from MongoDB
        fz.normalize_snapshot_times(inputs)
        self.assertEqual(inputs.pool_snapshots[0]["first_synced_at"], datetime(2026, 11, 24, 19, 15))


class CompatibilityTest(unittest.TestCase):
    def test_freezes_without_extension_fields_still_load(self):
        p = json.loads(canonical_json(freeze_payload(make_db(capture_at=CAPTURED))))
        for key in ("base_dataset_fingerprint", "training_extension", "training_cutoff", "training_input_fingerprint"):
            del p["dataset"][key]
        doc = {"format": fz.FREEZE_FORMAT, "payload": p, "payload_sha256": canonical_sha256(p)}
        import tempfile, pathlib
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "old.json"
            path.write_text(canonical_json(doc), encoding="utf-8")
            self.assertEqual(fz.load_freeze(path)["payload_sha256"], doc["payload_sha256"])

    def test_backtests_keep_their_stored_pd_v1_semantics(self):
        db = missing_round_db()
        freeze_payload(db)  # a freeze must not change what backtests read
        inputs = run(load_backtest_inputs(FantasyRepository(db)))
        self.assertFalse([t for t in inputs.targets if t["round_id"] == R2])  # still missing: never filled in place
        with self.assertRaisesRegex(Exception, "no matchday could be evaluated"):
            run_backtest(inputs, {"wa": MODELS["wa_uefa_v1_1"]})  # round 1 has no feature rows here; round 2 has no targets


def fz_deadline():
    from tests.test_freeze import deadline
    return deadline()


if __name__ == "__main__":
    unittest.main()
