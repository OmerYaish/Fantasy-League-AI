"""Final historical feature evaluation: feature policy, research model wrapper and robustness summary."""
import math
import os
import unittest
from dataclasses import replace

from app.prediction import final_feature_evaluation as ffe
from app.prediction.gradient_boosting import EXPERIMENTS, GradientBoosting, GradientBoostingConfig
from app.prediction.interface import freeze, row_key
from app.prediction.registry import MODELS
from tests.test_event_based import candidates, training

POINT_FIELDS = ffe.CURRENT_POINTS_FIELDS + ffe.PREVIOUS_POINTS_FIELDS


def row(season, prev=None, **extra):
    base = {"season_id": season, "round_id": 1, "player_id": 7, "prev_season_id": prev, "minutes": 450,
            "goals": 2, "goals_per_90": 0.4, "clean_sheets_60": 1, "apps": 5}
    base.update({f: 1.5 for f in POINT_FIELDS})
    base.update(extra)
    return base


class FeaturePolicyTest(unittest.TestCase):
    def test_unverified_seasons_lose_every_points_feature(self):
        out = ffe.mask_points_features(row(8, prev=5))
        self.assertTrue(all(out[f] is None for f in POINT_FIELDS))

    def test_season12_keeps_exact_current_points_but_not_censored_previous_season(self):
        out = ffe.mask_points_features(row(12, prev=8))
        self.assertTrue(all(out[f] == 1.5 for f in ffe.CURRENT_POINTS_FIELDS))
        self.assertTrue(all(out[f] is None for f in ffe.PREVIOUS_POINTS_FIELDS))

    def test_position_free_history_and_input_are_untouched(self):
        r = row(8, prev=5)
        out = ffe.mask_points_features(r)
        for f in ("minutes", "goals", "goals_per_90", "clean_sheets_60", "apps"):
            self.assertEqual(out[f], r[f])
        self.assertEqual(r["points_avg_known"], 1.5)  # no in-place change

    def test_nothing_is_imputed(self):
        out = ffe.mask_points_features(row(8, prev=5))
        self.assertEqual({k for k, v in out.items() if v is None}, set(POINT_FIELDS))

    def test_verified_season_set_must_match_target_flags(self):
        tr = training()
        bad = [dict(t, scoring_rules_verified=True, season_id=8) for t in tr.targets]
        with self.assertRaises(ValueError):
            ffe.check_verified_seasons(replace(tr, targets=freeze(bad)))


FAST = GradientBoostingConfig(max_iter=12, min_samples_leaf=2, min_training_rows=2)


class ResearchModelTest(unittest.TestCase):
    def patched(self, base, lp, fp):
        model = ffe.ResearchGB(base, lp, fp)
        model.config = replace(FAST, two_stage=model.config.two_stage)
        return model

    def test_no_policy_wrapper_equals_registered_model(self):
        tr = training()
        ref = GradientBoosting(FAST)
        ref.fit(tr)
        same = self.patched("gb_v4", None, None)
        same.fit(tr)
        rows = candidates()
        self.assertEqual(ref.predict(rows), same.predict(rows))

    def test_variants_keep_registered_hyperparameters_and_versions(self):
        for name, (base, lp, fp) in ffe.VARIANTS.items():
            model = ffe.ResearchGB(base, lp, fp)
            self.assertEqual(model.config, EXPERIMENTS[base])
            self.assertEqual(model.name, name)
            for p in (lp, fp):
                if p:
                    self.assertIn(p, model.version)
        self.assertEqual(len(ffe.VARIANTS), 6)
        self.assertNotIn(next(iter(ffe.VARIANTS)), MODELS)  # never registered

    def test_feature_policy_masks_training_and_prediction_and_is_deterministic(self):
        tr = training()
        tr = replace(tr, targets=freeze([dict(t, scoring_rules_verified=t["season_id"] in ffe.VERIFIED_SCORING_SEASONS)
                                         for t in tr.targets]))
        a, b = self.patched("gb_v4", None, "verified_points_features_v1"), self.patched("gb_v4", None, "verified_points_features_v1")
        a.fit(tr)
        b.fit(tr)
        rows = candidates()
        self.assertEqual(a.predict(rows), b.predict(rows))
        self.assertTrue(all(v is None or math.isfinite(v) for v in a.predict(rows).values()))
        missing = a.fit_summary["missing_feature_counts"]
        n = a.fit_summary["training_rows"]
        self.assertEqual(missing["prev_points_avg_known"], n)  # every previous season here is unverified

    def test_two_stage_appearance_probabilities_unchanged_by_feature_policy(self):
        tr = training()
        tr = replace(tr, targets=freeze([dict(t, scoring_rules_verified=t["season_id"] in ffe.VERIFIED_SCORING_SEASONS)
                                         for t in tr.targets]))
        a, b = self.patched("gb_v4_two_stage", None, None), self.patched("gb_v4_two_stage", None, "verified_points_features_v1")
        a.fit(tr)
        b.fit(tr)
        rows = candidates()
        self.assertEqual(a.predict_appearance(rows), b.predict_appearance(rows))


class RobustnessTest(unittest.TestCase):
    def test_leave_one_out_and_blocks(self):
        scores = {"base": [10, 10, 10, 10, 10, 10], "v": [5, 20, 10, 12, 10, 10]}
        r = ffe.robustness(scores, {"base": "base", "v": "base"})["v"]
        self.assertEqual(r["total_diff"], 7)
        self.assertEqual((r["rounds_better"], r["rounds_worse"]), (2, 1))
        self.assertEqual(r["md1_4"], 47)
        self.assertEqual(r["leave_one_round_out_diff"]["MD2"], -3)
        self.assertAlmostEqual(r["largest_single_round_share_of_gain"], 10 / 7)

    def test_missing_rounds_are_not_counted(self):
        scores = {"base": [10, 10, 10, 10, 10, 10], "v": [None, 12, 10, 10, 10, 10]}
        r = ffe.robustness(scores, {"base": "base", "v": "base"})["v"]
        self.assertEqual(r["total_diff"], 2)
        self.assertNotIn("MD1", r["leave_one_round_out_diff"])


class IsolationTest(unittest.TestCase):
    def test_research_module_is_not_imported_by_the_application(self):
        root = os.path.join(os.path.dirname(__file__), "..", "app")
        for dirpath, _, files in os.walk(root):
            for f in files:
                if f.endswith(".py") and f not in ("final_feature_evaluation.py", "recommendation_tables.py"):
                    with open(os.path.join(dirpath, f), encoding="utf-8") as fh:
                        self.assertNotIn("final_feature_evaluation", fh.read(), f)


if __name__ == "__main__":
    unittest.main()
