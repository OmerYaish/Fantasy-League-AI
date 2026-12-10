"""Validity of the recommendation predictions (app/services/recommendation_predictions.py): only the selected model,
only the upcoming round, never after its deadline, never stale, never another model on failure."""
import asyncio
import unittest
from datetime import UTC, datetime, timedelta

from app.prediction.gradient_boosting import EXPERIMENTS as GB_EXPERIMENTS
from app.prediction.historical_labels import MODEL_ID
from app.services.deadlines import RoundDeadline
from app.services.recommendation_predictions import (FAILURE_HOLD, MAX_AGE, PredictionCache, PredictionsUnavailable, SourceKey,
                                                     table_from_payload)

NOW = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
DEADLINE = RoundDeadline(12, 291, datetime(2027, 1, 19, 17, 15, tzinfo=UTC), datetime(2027, 1, 19, 17, 45, tzinfo=UTC),
                         datetime(2027, 1, 20, 20, 0, tzinfo=UTC), 18, None)
KEY = SourceKey(12, 291, DEADLINE.deadline, "capture-a", "selection-a")
FINGERPRINT = GB_EXPERIMENTS["gb_v4_two_stage"].fingerprint


def payload(round_id=291, name=MODEL_ID, version=f"4.0+{FINGERPRINT}+historical_labels_v1", fingerprint=FINGERPRINT,
            label="historical_labels_v1", feature=None, rows=None):
    rows = rows if rows is not None else [
        {"player_id": 1, "expected_points": 2.5, "abstained": False},
        {"player_id": 2, "expected_points": None, "abstained": True},
        {"player_id": 3, "expected_points": 4.0, "abstained": False}]
    return {"season_id": 12, "round_id": round_id, "fingerprints": {"inputs_sha256": "abc"},
            "models": {MODEL_ID: {"name": name, "version": version, "config_fingerprint": fingerprint,
                                  "fit_summary": {"label_policy": label, "feature_policy": feature}, "predictions": rows}}}


class PayloadTest(unittest.TestCase):
    def test_keeps_the_selected_models_values_only(self):
        table = table_from_payload(payload(), KEY, NOW)
        self.assertEqual(table.values, {1: 2.5, 3: 4.0})  # an abstention is missing, never zero
        self.assertEqual((table.model_id, table.config_fingerprint), (MODEL_ID, FINGERPRINT))

    def test_refuses_another_round_model_version_or_policy(self):
        bad = {"wrong_round": payload(round_id=290), "model_missing": payload(name="gb_v4_two_stage"),
               "model_mismatch": payload(version=f"4.0+{FINGERPRINT}")}
        bad["model_mismatch_fp"] = payload(fingerprint=GB_EXPERIMENTS["gb_v4"].fingerprint)
        bad["model_mismatch_label"] = payload(label=None)
        bad["model_mismatch_feature"] = payload(feature="verified_points_features_v1")
        bad["no_predictions"] = payload(rows=[])
        for case, p in bad.items():
            with self.subTest(case), self.assertRaises(PredictionsUnavailable) as ctx:
                table_from_payload(p, KEY, NOW)
            self.assertEqual(ctx.exception.reason, case.removesuffix("_fp").removesuffix("_label").removesuffix("_feature"))


class CacheTest(unittest.TestCase):
    def setUp(self):
        self.calls = []

        async def builder(repo, deadline, now):
            self.calls.append(now)
            return payload()
        self.cache = PredictionCache(builder)

    def get(self, key=KEY, now=NOW):
        return asyncio.run(self.cache.get(None, key, DEADLINE, now))

    def test_builds_once_and_reuses_while_the_inputs_are_the_same(self):
        self.get()
        self.get(now=NOW + timedelta(minutes=5))
        self.assertEqual(len(self.calls), 1)

    def test_rebuilds_when_the_pool_capture_or_selection_changes_or_it_is_old(self):
        self.get()
        self.get(SourceKey(12, 291, DEADLINE.deadline, "capture-b", "selection-a"))
        self.get(SourceKey(12, 291, DEADLINE.deadline, "capture-b", "selection-b"))
        self.get(SourceKey(12, 291, DEADLINE.deadline, "capture-b", "selection-b"), NOW + MAX_AGE + timedelta(seconds=1))
        self.assertEqual(len(self.calls), 4)

    def test_nothing_is_made_or_served_after_the_deadline(self):
        self.get()
        with self.assertRaises(PredictionsUnavailable) as ctx:
            self.get(now=DEADLINE.deadline)
        self.assertEqual(ctx.exception.reason, "deadline_passed")
        self.assertEqual(len(self.calls), 1)

    def test_a_failed_inference_is_unavailable_and_drops_the_old_table(self):
        self.get()

        async def failing(repo, deadline, now):
            raise RuntimeError("fit failed")
        self.cache._builder = failing
        with self.assertRaises(PredictionsUnavailable) as ctx:
            self.get(SourceKey(12, 291, DEADLINE.deadline, "capture-b", "selection-a"))
        self.assertEqual(ctx.exception.reason, "inference_failed")
        self.assertIsNone(self.cache.table)


class ConcurrencyTest(unittest.TestCase):
    def test_concurrent_requests_share_one_build(self):
        calls = []

        async def slow(repo, deadline, now):
            calls.append(now)
            await asyncio.sleep(0.05)
            return payload()
        cache = PredictionCache(slow)

        async def many():
            return await asyncio.gather(*(cache.get(None, KEY, DEADLINE, NOW) for _ in range(8)))
        tables = asyncio.run(many())
        self.assertEqual(len(calls), 1)
        self.assertTrue(all(t is tables[0] for t in tables))

    def test_a_failure_is_not_rebuilt_by_waiting_or_later_requests_until_the_hold_ends(self):
        calls = []

        async def failing(repo, deadline, now):
            calls.append(now)
            await asyncio.sleep(0.05)
            raise RuntimeError("fit failed")
        cache = PredictionCache(failing)

        async def many():
            return await asyncio.gather(*(cache.get(None, KEY, DEADLINE, NOW) for _ in range(5)), return_exceptions=True)
        results = asyncio.run(many())
        self.assertEqual(len(calls), 1)
        self.assertTrue(all(isinstance(r, PredictionsUnavailable) and r.reason == "inference_failed" for r in results))
        with self.assertRaises(PredictionsUnavailable):
            asyncio.run(cache.get(None, KEY, DEADLINE, NOW + FAILURE_HOLD - timedelta(seconds=1)))
        self.assertEqual(len(calls), 1)
        other = SourceKey(12, 291, DEADLINE.deadline, "capture-b", "selection-a")  # new inputs: try again at once
        with self.assertRaises(PredictionsUnavailable):
            asyncio.run(cache.get(None, other, DEADLINE, NOW))
        with self.assertRaises(PredictionsUnavailable):
            asyncio.run(cache.get(None, KEY, DEADLINE, NOW + FAILURE_HOLD))
        self.assertEqual(len(calls), 3)

    def test_a_payload_of_the_wrong_model_is_also_held_and_never_cached(self):
        async def wrong(repo, deadline, now):
            return payload(feature="verified_points_features_v1")
        cache = PredictionCache(wrong)
        with self.assertRaises(PredictionsUnavailable) as ctx:
            asyncio.run(cache.get(None, KEY, DEADLINE, NOW))
        self.assertEqual(ctx.exception.reason, "model_mismatch")
        self.assertIsNone(cache.table)
