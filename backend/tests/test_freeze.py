"""Prospective freezes: deadlines, snapshot immutability, freezing, evaluation and their safeguards."""
import asyncio
import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from pymongo.errors import BulkWriteError

from app.core.canonical import canonical_json, canonical_sha256
from app.prediction import freeze as fz
from app.prediction.backtest import RESULT_DELAY
from app.repositories.fantasy import FantasyRepository
from app.services import deadlines
from app.services.deadlines import DeadlineUnverifiable, from_sport5, round_deadline, to_sport5_naive
from app.services.prediction_dataset import build_dataset, load_inputs
from app.services.sport5_selection import RULE_VERSION, statuses_checksum
from tests.db.fake_mongo import FakeDatabase
from tests.db.test_sync import BEFORE_DEADLINE, docs, sync_fake
from tests.ingestion.payloads import CURRENT_ROUND, FakeSport5, envelope, teams_and_players

S, R1, R2, R3 = 12, 101, 102, 103
A, B, C, D = 1, 2, 3, 4
K1, K2, K3 = datetime(2026, 9, 8, 19, 45), datetime(2026, 9, 15, 19, 45), datetime(2026, 9, 22, 19, 45)
DEADLINE_LOCAL = datetime(2026, 9, 22, 19, 15)  # naive Sport5 (Israel) time
PLAYERS = {A: (10, 11), B: (20, 21), C: (30, 31), D: (40, 41)}
POSITION = {10: 3, 11: 2, 20: 3, 21: 2, 30: 4, 31: 1, 40: 3, 41: 2}
FREEZE_MODELS = ("wa_uefa_v1_1", "gb_v4", "gb_v4_two_stage", "event_v3")
run = asyncio.run


def utc(local_naive):
    return from_sport5(local_naive).astimezone(UTC)


def deadline():
    return round_deadline(S, R3, K3 - timedelta(days=6), DEADLINE_LOCAL, [K3, K3 + timedelta(hours=2)])


def fixture(fid, rnd, a, b, kickoff, ga=None, gb=None):
    return {"season_id": S, "id": fid, "round_id": rnd, "team_a_id": a, "team_b_id": b, "kickoff": kickoff,
            "is_finished": ga is not None, "team_a_goals": ga, "team_b_goals": gb}


def appearance(pid, fid, rnd, team, points=2, minutes=90, conceded=0):
    return {"season_id": S, "player_id": pid, "fixture_id": fid, "round_id": rnd, "team_id": team, "source": "reconstructed",
            "started": True, "minutes": minutes, "goals_conceded": conceded, "points": points, "position_code": POSITION.get(pid, 3),
            "status": "ok", "appearance_status": "verified", "issues": [], "match_issues": [],
            "components": {"Goals": 0, "Assists": 0, "OwnGoals": 0, "YellowCards": 0, "RedCards": 0, "PenaltiesMissed": 0,
                           "PenaltiesStopped": 0, "MinutesPlayed": 2, "CleanGames": 0, "GoalsAbsorbed": 0}}


def snapshot_row(pid, team, **extra):
    return {"player_id": pid, "team_id": team, "position_code": POSITION.get(pid), "price": 5_000_000.0, "injured_status_code": 0,
            "expelled_status_code": 0, "missing_status_code": 0, "official_points": 0, **extra}


def make_db(capture_at=None, legacy_at=None, stored_feature_rounds=(R1, R2), stored_target_rounds=(R1, R2)):
    db = FakeDatabase()
    db.seasons.docs.append({"_id": 1, "id": S, "is_current": True})
    for i, (rid, k) in enumerate(((R1, K1), (R2, K2), (R3, K3)), start=1):
        db.rounds.docs.append({"_id": rid, "season_id": S, "id": rid, "index": i, "title": None, "start": k})
    for t in (A, B, C, D):
        db.teams.docs.append({"_id": t, "season_id": S, "id": t, "name": f"team {t}"})
        db.uefa_club_strength_preseason.docs.append({"_id": t, "sport5_season_id": S, "sport5_team_id": t, "weighted_strength": 10.0 * t,
                                                     "ranking_presence": "ranked", "official_ten_year_coefficient": 50.0,
                                                     "association_floor_applied": False, "feature_version": "uefa_preseason_v1",
                                                     "retrieved_at": datetime(2026, 11, 17), "snapshot_sha256": "x"})
    fixtures = [fixture(1, R1, A, B, K1, 2, 0), fixture(2, R1, C, D, K1 + timedelta(hours=2), 1, 1),
                fixture(3, R2, A, C, K2, 0, 1), fixture(4, R2, B, D, K2, 3, 0),
                fixture(5, R3, A, D, K3), fixture(6, R3, B, C, K3 + timedelta(hours=2))]
    for f in fixtures:
        db.fixtures.docs.append({"_id": f["id"], **f})
    n = 0
    for fid, rnd, teams in ((1, R1, (A, B)), (2, R1, (C, D)), (3, R2, (A, C)), (4, R2, (B, D))):
        for team in teams:
            for pid in PLAYERS[team]:
                n += 1
                db.player_match_stats.docs.append({"_id": n, **appearance(pid, fid, rnd, team, points=2 + pid % 3)})
    for team, pids in PLAYERS.items():
        for pid in pids:
            db.players.docs.append({"_id": pid, "season_id": S, "id": pid, "team_id": team, "name": f"player {pid}"})
    rows = [snapshot_row(pid, team) for team, pids in PLAYERS.items() for pid in pids] + [snapshot_row(99, A, missing_status_code=2)]
    if legacy_at is not None:
        for i, r in enumerate(rows):
            db.player_snapshots.docs.append({"_id": i + 1, "season_id": S, "round_id": R3, **r,
                                             "first_synced_at": legacy_at, "synced_at": legacy_at})
    if capture_at is not None:
        rows = sorted(rows, key=lambda r: r["player_id"])
        db.pool_captures.docs.append({"_id": 1, "capture_id": "cap1", "season_id": S, "round_id": R3,
                                      "captured_at": capture_at.astimezone(UTC).replace(tzinfo=None),
                                      "players": rows, "rows_sha256": canonical_sha256(rows)})
    # Stored pd_v1 for the completed rounds (as the dataset command would have written it).
    build = run(_build(db))
    for i, r in enumerate(x for x in build.features if x["round_id"] in stored_feature_rounds):
        db.prediction_features.docs.append({"_id": i + 1, **r})
    for i, t in enumerate(x for x in build.targets if x["round_id"] in stored_target_rounds):
        db.prediction_targets.docs.append({"_id": i + 1, **t})
    approve_selection(db, {pid for pids in PLAYERS.values() for pid in pids})
    return db


def approve_selection(db, selectable, hidden=(99,)):
    """The season's approved Sport5 selection, approved long before the freeze (its age never matters)."""
    doc = {"_id": "sel", "season_id": S, "round_id": R1, "captured_at": datetime(2025, 1, 1), "rule_version": RULE_VERSION,
           "selectable_ids": sorted(selectable), "not_in_roster_ids": sorted(hidden), "club_not_in_round_ids": [],
           "snapshot_id": "approved", "source": "test", "written_by": "test", "counts": {}}
    doc["statuses_sha256"] = statuses_checksum(doc)
    db.sport5_selection.docs[:] = [doc]


async def _build(db):
    inputs = await load_inputs(FantasyRepository(db))
    return build_dataset(inputs, datetime(2026, 9, 20))


NOW = utc(DEADLINE_LOCAL - timedelta(hours=3))
CAPTURED = utc(DEADLINE_LOCAL - timedelta(days=1))


def freeze_payload(db, now=NOW, models=FREEZE_MODELS):
    return run(fz.build_freeze(FantasyRepository(db), S, 3, models, deadline(), now, {"source": "test"}))


class DeadlineTest(unittest.TestCase):
    def test_sport5_times_are_israel_local_not_utc(self):
        self.assertEqual(from_sport5(datetime(2026, 11, 24, 19, 15)).isoformat(), "2026-11-24T19:15:00+02:00")
        self.assertEqual(from_sport5(datetime(2026, 7, 1, 19, 15)).utcoffset(), timedelta(hours=3))  # summer time
        self.assertEqual(utc(datetime(2026, 11, 24, 19, 15)), datetime(2026, 11, 24, 17, 15, tzinfo=UTC))
        self.assertEqual(to_sport5_naive(datetime(2026, 11, 24, 17, 15, tzinfo=UTC)), datetime(2026, 11, 24, 19, 15))
        with self.assertRaises(DeadlineUnverifiable):
            to_sport5_naive(datetime(2026, 11, 24, 17, 15))

    def test_deadline_checks(self):
        d = deadline()
        self.assertFalse(d.passed(utc(DEADLINE_LOCAL) - timedelta(seconds=1)))
        self.assertTrue(d.passed(utc(DEADLINE_LOCAL)))
        with self.assertRaises(DeadlineUnverifiable):
            d.passed(datetime(2026, 9, 22, 12))  # naive "now" is refused
        for window_end, kickoffs in ((None, [K3]), (K3 + timedelta(minutes=1), [K3]), (DEADLINE_LOCAL, []),
                                     (K3 - timedelta(days=40), [K3])):
            with self.assertRaises(DeadlineUnverifiable):
                round_deadline(S, R3, None, window_end, kickoffs)

    def test_missing_time_zone_fails_safe(self):
        with mock.patch("zoneinfo.ZoneInfo", side_effect=KeyError("no tz")):
            with self.assertRaises(DeadlineUnverifiable):
                deadlines.sport5_zone()


class SnapshotGuardTest(unittest.TestCase):
    """Syncs of the fixture Sport5 round, whose transfer deadline is 2026-10-12 19:15 Israel time."""

    AFTER = datetime(2026, 10, 12, 17, 15, tzinfo=UTC)  # exactly the deadline

    def pool(self, price):
        pool = teams_and_players()
        for team in pool:
            for p in team["players"] or []:
                p["price"] = price
        return FakeSport5(Players__GetTeamsAndPlayers=envelope(pool))

    def test_pre_deadline_sync_captures_and_post_deadline_sync_changes_nothing(self):
        db = FakeDatabase()
        summary = sync_fake(db, self.pool(6_000_000.0))
        self.assertIn("stored", summary.snapshot_status)
        self.assertEqual(len(docs(db, "pool_captures")), 1)
        before = [dict(d) for d in docs(db, "player_snapshots")]
        captures = [dict(d) for d in docs(db, "pool_captures")]
        summary = sync_fake(db, self.pool(9_000_000.0), synced_at=datetime(2026, 11, 5, tzinfo=UTC), clock=lambda: self.AFTER)
        self.assertIn("has passed", summary.snapshot_status)
        self.assertEqual(docs(db, "player_snapshots"), before)
        self.assertEqual(docs(db, "pool_captures"), captures)

    def test_snapshots_are_never_overwritten_and_captures_are_appended(self):
        db = FakeDatabase()
        sync_fake(db, self.pool(6_000_000.0))
        first = {d["player_id"]: (d["price"], d["first_synced_at"], d["captured_at"]) for d in docs(db, "player_snapshots")}
        later = BEFORE_DEADLINE + timedelta(hours=1)
        sync_fake(db, self.pool(7_000_000.0), synced_at=datetime(2026, 11, 5, tzinfo=UTC), clock=lambda: later)
        self.assertEqual({d["player_id"]: (d["price"], d["first_synced_at"], d["captured_at"]) for d in docs(db, "player_snapshots")}, first)
        caps = sorted(docs(db, "pool_captures"), key=lambda c: c["captured_at"])
        self.assertEqual([{r["price"] for r in c["players"]} for c in caps], [{6_000_000.0}, {7_000_000.0}])
        self.assertTrue(all(canonical_sha256(c["players"]) == c["rows_sha256"] for c in caps))
        # capture time (fetch) is distinct from processing times
        self.assertEqual(caps[1]["captured_at"], later.replace(tzinfo=None))

    def test_retry_with_identical_capture_is_not_duplicated(self):
        db = FakeDatabase()
        sync_fake(db)
        summary = sync_fake(db)
        self.assertIn("already stored", summary.snapshot_status)
        self.assertEqual(len(docs(db, "pool_captures")), 1)

    def test_deadline_crossed_during_sync_writes_nothing(self):
        db = FakeDatabase()
        times = iter([BEFORE_DEADLINE, BEFORE_DEADLINE, self.AFTER, self.AFTER, self.AFTER, self.AFTER])
        summary = sync_fake(db, clock=lambda: next(times))
        self.assertIn("passed during the sync", summary.snapshot_status)
        self.assertEqual(docs(db, "pool_captures"), [])
        self.assertEqual(docs(db, "player_snapshots"), [])

    def test_unverifiable_deadline_fails_safe(self):
        db = FakeDatabase()
        with mock.patch("app.services.sync.season_round_deadline", side_effect=DeadlineUnverifiable("no tz")):
            summary = sync_fake(db)
        self.assertIn("cannot be verified", summary.snapshot_status)
        self.assertEqual(docs(db, "player_snapshots"), [])

    def test_concurrent_duplicate_inserts_are_treated_as_existing(self):
        class Racing:
            async def bulk_write(self, ops, ordered=False):
                raise BulkWriteError({"writeErrors": [{"code": 11000}], "nUpserted": 1})

        class OtherError(Racing):
            async def bulk_write(self, ops, ordered=False):
                raise BulkWriteError({"writeErrors": [{"code": 121}], "nUpserted": 0})

        for collection, should_raise in ((Racing(), False), (OtherError(), True)):
            repo = FantasyRepository({"player_snapshots": collection})
            call = repo.insert_missing("player_snapshots", [{"season_id": 1, "round_id": 1, "player_id": 1}], ("season_id", "round_id", "player_id"))
            if should_raise:
                with self.assertRaises(BulkWriteError):
                    run(call)
            else:
                self.assertEqual(run(call).inserted, 1)


class FreezeTest(unittest.TestCase):
    def setUp(self):
        self.db = make_db(capture_at=CAPTURED)

    def test_new_predictions_follow_the_approved_sport5_selection_not_uefa_registration(self):
        # The approved selection (years old) hides club D's players; UEFA evidence that 21 is not registered is ignored.
        approve_selection(self.db, {10, 11, 20, 21, 30, 31}, hidden=(40, 41, 99))
        self.db.player_eligibility.docs[:] = [
            {"_id": pid, "season_id": S, "player_id": pid, "status": "not_verified" if pid == 21 else "verified_registered",
             "selectable": pid != 21, "refresh_id": "r1"} for pids in PLAYERS.values() for pid in pids]
        p = freeze_payload(self.db)
        excluded = {e["player_id"]: e["reason"] for e in p["population"]["excluded"]}
        self.assertEqual(excluded, {99: "stale_pool_entry", 40: "not_selectable_in_sport5", 41: "not_selectable_in_sport5"})
        self.assertEqual(p["population"]["eligible"], 6)
        self.assertEqual((p["population"]["selection"]["snapshot_id"], p["population"]["selection"]["selectable"]), ("approved", 6))
        for block in p["models"].values():
            self.assertIn(21, [r["player_id"] for r in block["predictions"]])
            self.assertNotIn(40, [r["player_id"] for r in block["predictions"]])
        self.assertIn(40, {t["player_id"] for t in self.db.prediction_targets.docs})  # training history untouched

    def test_missing_or_corrupt_selection_refuses_to_freeze(self):
        self.db.sport5_selection.docs[0]["selectable_ids"].append(12345)  # tampered
        with self.assertRaisesRegex(fz.FreezeError, "checksum"):
            freeze_payload(self.db)
        self.db.sport5_selection.docs[:] = []
        with self.assertRaisesRegex(fz.FreezeError, "missing"):
            freeze_payload(self.db)

    def test_freeze_contents(self):
        p = freeze_payload(self.db)
        self.assertEqual((p["round_id"], p["snapshot"]["kind"], p["snapshot"]["id"]), (R3, "pool_capture", "cap1"))
        self.assertEqual(p["population"]["excluded"], [{"player_id": 99, "team_id": A, "reason": "stale_pool_entry"}])
        self.assertEqual(p["population"]["eligible"], 8)
        self.assertEqual(sorted(p["models"]), sorted(FREEZE_MODELS))
        self.assertEqual(p["dataset"]["training_matchdays"], [[S, 1], [S, 2]])
        for name, block in p["models"].items():
            self.assertEqual(len(block["predictions"]), 8)
            self.assertEqual(block["coverage"]["predicted"] + sum(block["coverage"]["abstentions"].values()), 8)
            self.assertTrue(all(r["abstained"] == (r["expected_points"] is None) for r in block["predictions"]))
        stored = json.loads(canonical_json(p))  # as written to the file
        self.assertTrue(all(r["max_source_kickoff"] < "2026-09-22T19:45" for r in stored["population"]["eligible_rows"]))
        self.assertNotIn("mongodb", canonical_json(p).lower())

    def test_refuses_after_deadline_and_late_snapshots(self):
        with self.assertRaisesRegex(fz.FreezeError, "has passed"):
            freeze_payload(self.db, now=utc(DEADLINE_LOCAL))
        late = make_db(capture_at=utc(DEADLINE_LOCAL + timedelta(minutes=5)))
        with self.assertRaisesRegex(fz.FreezeError, "no pool snapshot"):
            freeze_payload(late)
        legacy = make_db(capture_at=utc(DEADLINE_LOCAL + timedelta(minutes=5)), legacy_at=CAPTURED.replace(tzinfo=None))
        self.assertEqual(freeze_payload(legacy)["snapshot"]["kind"], "legacy_player_snapshots")

    def test_rewritten_legacy_snapshot_is_refused(self):
        db = make_db(legacy_at=CAPTURED.replace(tzinfo=None))
        db.player_snapshots.docs[0]["synced_at"] = CAPTURED.replace(tzinfo=None) + timedelta(days=1)
        with self.assertRaisesRegex(fz.FreezeError, "rewritten after their first capture"):
            freeze_payload(db)

    def test_refuses_exploratory_dummy_and_unknown_models(self):
        for name in ("EXP_event_v3_1_pool_missing", "dummy_player_mean", "EXP_wa_uefa_availability"):
            with self.assertRaises(fz.FreezeError):
                fz.validate_models([name])

    def test_retrospective_position_inputs_are_refused(self):
        original = fz.build_dataset

        def tampered(inputs, built_at, *a, **k):
            build = original(inputs, built_at, *a, **k)
            for r in build.features:
                if r["round_id"] == R3:
                    r["position_source"] = "exploratory_current_season_pool"
            return build

        with mock.patch.object(fz, "build_dataset", tampered):
            with self.assertRaisesRegex(fz.FreezeError, "retrospective"):
                freeze_payload(self.db)

    def test_missing_positions_make_strict_events_abstain(self):
        db = make_db(capture_at=CAPTURED)
        cap = db.pool_captures.docs[0]
        for r in cap["players"]:
            if r["player_id"] == 10:
                r["position_code"] = None
        cap["rows_sha256"] = canonical_sha256(cap["players"])
        p = freeze_payload(db)
        row = next(r for r in p["models"]["event_v3"]["predictions"] if r["player_id"] == 10)
        self.assertTrue(row["abstained"])
        self.assertIn("position", row["abstention_reason"])

    def test_round_with_results_cannot_be_frozen(self):
        self.db.prediction_targets.docs.append({"_id": 999, "dataset_version": "pd_v1", "season_id": S, "round_id": R3, "round_index": 3,
                                                "player_id": 10, "target_points": 2, "target_quality": "official"})
        with self.assertRaises(fz.FreezeError):
            freeze_payload(self.db)

    def test_reproducible_serialization_and_hashes(self):
        a, b = freeze_payload(self.db), freeze_payload(self.db)
        self.assertEqual(canonical_sha256(a), canonical_sha256(b))
        c = freeze_payload(self.db, now=NOW + timedelta(minutes=1))
        self.assertNotEqual(canonical_sha256(a), canonical_sha256(c))
        self.assertEqual(a["fingerprints"]["outputs_sha256"], c["fingerprints"]["outputs_sha256"])
        self.assertEqual(canonical_json({"b": 1, "a": [1.5, None]}), canonical_json({"a": [1.5, None], "b": 1}))
        with self.assertRaises(ValueError):
            canonical_json({"x": float("nan")})


class WriteAndLoadTest(unittest.TestCase):
    def setUp(self):
        self.payload = freeze_payload(make_db(capture_at=CAPTURED))
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_once_ledger_and_verification(self):
        first = fz.write_freeze(self.payload, self.out)
        doc = fz.load_freeze(Path(first["path"]), expected_payload_sha=first["payload_sha256"])
        self.assertEqual(doc["payload_sha256"], first["payload_sha256"])
        content = Path(first["path"]).read_bytes()
        with self.assertRaisesRegex(fz.FreezeError, "already frozen"):
            fz.write_freeze(self.payload, self.out)
        with self.assertRaises(FileExistsError):  # the same artifact can never be rewritten
            fz.write_freeze(self.payload, self.out, allow_additional=True)
        self.assertEqual(Path(first["path"]).read_bytes(), content)
        later = {**self.payload, "predicted_at": (datetime.fromisoformat(self.payload["predicted_at"]) + timedelta(minutes=1)).isoformat()}
        second = fz.write_freeze(later, self.out, allow_additional=True)
        self.assertEqual(second["earlier_freezes_of_round"], 1)
        ledger = [json.loads(x) for x in (self.out / fz.LEDGER).read_text(encoding="utf-8").splitlines()]
        self.assertEqual([x["payload_sha256"] for x in ledger], [first["payload_sha256"], second["payload_sha256"]])

    def test_concurrent_freeze_is_refused(self):
        (self.out / ".freeze.lock").write_text("busy")
        with self.assertRaisesRegex(fz.FreezeError, "in progress"):
            fz.write_freeze(self.payload, self.out)

    def test_tampering_is_detected(self):
        path = Path(fz.write_freeze(self.payload, self.out)["path"])
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["payload"]["models"]["gb_v4"]["predictions"][0]["expected_points"] = 99.0
        path.write_text(json.dumps(doc), encoding="utf-8")
        with self.assertRaisesRegex(fz.FreezeError, "hash mismatch"):
            fz.load_freeze(path)
        with self.assertRaisesRegex(fz.FreezeError, "externally recorded"):
            fz.load_freeze(Path(fz.write_freeze(self.payload, self.out / "b")["path"]), expected_payload_sha="0" * 64)


class EvaluationTest(unittest.TestCase):
    def setUp(self):
        self.db = make_db(capture_at=CAPTURED)
        self.payload = freeze_payload(self.db)
        self.document = {"format": fz.FREEZE_FORMAT, "payload": json.loads(canonical_json(self.payload)),
                         "payload_sha256": canonical_sha256(self.payload)}

    def complete_round(self):
        for f in self.db.fixtures.docs:
            if f["round_id"] == R3:
                f.update(is_finished=True, team_a_goals=1, team_b_goals=0)
        n = 1000
        for fid, teams in ((5, (A, D)), (6, (B, C))):
            for team in teams:
                for pid in PLAYERS[team]:
                    n += 1
                    self.db.player_match_stats.docs.append({"_id": n, **appearance(pid, fid, R3, team, points=6 if pid == 20 else 1)})
        self.db.player_match_stats.docs.append({"_id": 2000, **appearance(55, 5, R3, A, points=3) | {"position_code": 3}})  # debutant
        self.db.player_snapshots.docs.clear()

    def evaluate(self, **kw):
        after = utc(K3 + timedelta(days=2))
        return run(fz.evaluate_freeze(FantasyRepository(self.db), self.document, after, **kw))

    def test_refuses_before_the_matchday_is_complete(self):
        with self.assertRaisesRegex(fz.FreezeError, "not complete"):
            self.evaluate()

    def test_scores_frozen_predictions_without_rerunning_models(self):
        self.complete_round()
        # later changes to player records must not change the frozen population
        self.db.players.docs.append({"_id": 777, "season_id": S, "id": 777, "team_id": A, "name": "new signing"})
        with mock.patch.object(fz, "MODELS", {n: _no_predict(f) for n, f in fz.MODELS.items()}):
            report = self.evaluate()
        self.assertEqual(report["population"]["eligible"], 8)
        outside = {x["player_id"]: x["reason"] for x in report["population"]["appeared_outside_frozen_population"]}
        self.assertEqual(outside, {55: "not_in_frozen_population"})
        res = report["results"]["verified"]
        self.assertEqual(res["eligible_with_valid_target"], 8)
        wa = res["own_predictions"]["wa_uefa_v1_1"]
        frozen = {r["player_id"]: r["expected_points"] for r in self.payload["models"]["wa_uefa_v1_1"]["predictions"]}
        actual = {pid: (6 if pid == 20 else 1) for pid in frozen}
        self.assertEqual((wa["n"], wa["coverage"]), (8, 1.0))
        self.assertAlmostEqual(wa["mae"], sum(abs(frozen[p] - actual[p]) for p in frozen) / 8)
        top5 = res["own_predictions"]["event_v3"]["top5"]
        self.assertEqual(top5["best_points"], 6 + 4 * 1)  # oracle over the same frozen population
        self.assertEqual(top5["regret"], top5["best_points"] - top5["points"])
        # boosting abstained for every player at freeze time (too little training data): no rows, no common cohort
        self.assertEqual(res["own_predictions"]["gb_v4"]["n"], 0)
        self.assertEqual(res["common_population"]["n"], 0)
        self.assertEqual(self.payload["models"]["gb_v4"]["coverage"]["abstentions"], {"abstain_insufficient_training_targets": 8})

    def test_version_mismatch_is_refused(self):
        self.complete_round()
        self.document["payload"]["models"]["gb_v4"]["version"] = "4.0+other"
        with self.assertRaisesRegex(fz.FreezeError, "versions differ"):
            self.evaluate()


def _no_predict(factory):
    def make():
        model = factory()
        model.fit = model.predict = lambda *a, **k: (_ for _ in ()).throw(AssertionError("model re-run during evaluation"))
        return model
    return make


if __name__ == "__main__":
    unittest.main()
