"""The selected recommendation model, gb_v4_two_stage_historical_labels_v1: registry entry, configuration, version and
the historical_labels_v1 relabelling. The four original models stay unchanged."""
import unittest
from datetime import datetime
from unittest import mock

from app.prediction.gradient_boosting import EXPERIMENTS as GB_EXPERIMENTS, GradientBoosting
from app.prediction.historical_labels import (BASE_MODEL, LABEL_POLICY, MODEL_ID, RESEARCH_ID, TwoStageHistoricalLabels,
                                              relabel_historical)
from app.prediction.interface import TrainingData, freeze
from app.prediction.registry import MODELS


def training(targets, features=(), appearances=()):
    return TrainingData(cutoff_at=datetime(2026, 12, 1), matchdays=(), features=freeze(list(features)),
                        targets=freeze(list(targets)), appearances=freeze(list(appearances)))


class RegistryTest(unittest.TestCase):
    def test_selected_model_is_registered_under_its_own_name(self):
        self.assertEqual(MODEL_ID, "gb_v4_two_stage_historical_labels_v1")
        self.assertEqual(RESEARCH_ID, "gb_v4_two_stage__historical_labels_v1")
        model = MODELS[MODEL_ID]()
        self.assertIsInstance(model, TwoStageHistoricalLabels)
        self.assertEqual(model.name, MODEL_ID)

    def test_it_is_the_registered_two_stage_configuration_and_nothing_else(self):
        model = MODELS[MODEL_ID]()
        base = MODELS[BASE_MODEL]()
        self.assertEqual(model.config, GB_EXPERIMENTS["gb_v4_two_stage"])
        self.assertTrue(model.config.two_stage)
        self.assertEqual(model.config.fingerprint, base.config.fingerprint)
        self.assertEqual(model.version, f"{base.version}+{LABEL_POLICY}")
        self.assertNotIn("verified_points_features", model.version)

    def test_the_four_original_models_are_unchanged(self):
        for name in ("gb_v4", "gb_v4_two_stage"):
            model = MODELS[name]()
            self.assertIs(type(model), GradientBoosting)
            self.assertEqual(model.config, GB_EXPERIMENTS[name])
            self.assertNotIn(LABEL_POLICY, model.version)
        self.assertIn("event_v3", MODELS)
        self.assertIn("wa_uefa_v1_1", MODELS)


class RelabelTest(unittest.TestCase):
    rows = [
        {"player_id": 1, "season_id": 12, "scoring_rules_verified": True, "target_points": 9, "appeared": True},
        {"player_id": 2, "season_id": 8, "target_quality": "provisional_assumed_position", "provisional_points": 12,
         "target_points": None, "appeared": True},
        {"player_id": 2, "season_id": 8, "target_quality": "official", "target_points": 2, "appeared": True},
        {"player_id": 3, "season_id": 8, "target_quality": "official", "target_points": 1, "appeared": False},
    ]
    features = [{"player_id": 1, "position_code_assumed": 4}, {"player_id": 2, "position_code_assumed": 3},
                {"player_id": 3, "position_code_assumed": None}]

    def test_labels_are_corrected_with_the_fantasy_position_and_season12_is_untouched(self):
        out, counts = relabel_historical(training(self.rows, self.features))
        t = list(out.targets)
        self.assertEqual(dict(t[0]), self.rows[0])  # season 12: exact, unchanged
        self.assertEqual((t[1]["target_points"], t[1]["target_quality"]), (12, "reconstructed_rules_unverified"))
        self.assertEqual(t[2]["target_points"], 2)  # an exact past-season label stays
        self.assertIsNone(t[3]["target_points"])  # no fantasy position: leaves the regression only
        self.assertFalse(t[3]["appeared"])  # appearance labels are never changed
        self.assertEqual(counts, {"season12_unchanged": 1, "provisional_label_used": 1, "unchanged": 1,
                                  "excluded_no_assumed_position": 1})

    def test_the_input_training_data_is_not_modified(self):
        data = training(self.rows, self.features)
        relabel_historical(data)
        self.assertIsNone(data.targets[1]["target_points"])

    def test_fit_trains_the_base_model_on_the_corrected_labels(self):
        seen = {}
        with mock.patch.object(GradientBoosting, "fit", lambda self, tr: seen.setdefault("targets", tr.targets)):
            model = TwoStageHistoricalLabels()
            model.fit_summary = {}
            model.fit(training(self.rows, self.features))
        self.assertEqual(seen["targets"][1]["target_points"], 12)
        self.assertEqual(model.fit_summary["label_policy"], LABEL_POLICY)
        self.assertIsNone(model.fit_summary["feature_policy"])
