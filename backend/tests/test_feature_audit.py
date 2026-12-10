"""Shared feature audit: label-policy variants and diagnostics (research only)."""
import os
import unittest
from dataclasses import replace

from app.prediction import feature_audit as fa
from app.prediction.backtest import GROUPS, target_group
from app.prediction.gradient_boosting import EXPERIMENTS
from app.prediction.interface import freeze
from tests.test_event_based import training


def labelled_training():
    """Synthetic training with season-12 (verified) and past-season targets of every quality."""
    base = training()
    f0, t0 = dict(base.features[0]), dict(base.targets[0])
    feats, targets = [], []
    spec = [  # (season, player, quality, target_points, provisional_points, appeared, assumed position?)
        (12, 1, "official", 7.0, None, True, True),
        (12, 2, "no_appearance", 0.0, None, False, True),
        (8, 3, "reconstructed_rules_unverified", 2.0, 2.0, True, True),
        (8, 4, "provisional_assumed_position", None, 9.0, True, True),
        (8, 5, "unavailable", None, None, True, False),
        (8, 6, "reconstructed_rules_unverified", 1.0, 1.0, True, False),
        (8, 7, "no_appearance", 0.0, None, False, False),
    ]
    for season, pid, quality, points, prov, appeared, assumed in spec:
        feats.append({**f0, "season_id": season, "player_id": pid, "position_code_assumed": 3 if assumed else None})
        targets.append({**t0, "season_id": season, "player_id": pid, "target_quality": quality,
                        "target_points": points, "provisional_points": prov, "appeared": appeared,
                        "scoring_rules_verified": season == 12, "goals": 1 if pid == 4 else 0})
    return replace(base, features=freeze(feats), targets=freeze(targets), appearances=())


def by_player(tr):
    return {t["player_id"]: t for t in tr.targets}


class LabelPolicyTest(unittest.TestCase):
    def test_season12_labels_and_appearance_labels_never_change(self):
        tr = labelled_training()
        before = by_player(tr)
        for policy in fa.POLICIES:
            after = by_player(fa.relabel(tr, policy)[0])
            for pid in (1, 2):
                self.assertEqual(dict(after[pid]), dict(before[pid]), policy)
            self.assertEqual({p: t["appeared"] for p, t in after.items()},
                             {p: t["appeared"] for p, t in before.items()}, policy)

    def test_original_policy_censors_scoring_appearances(self):
        # The defect: the only past-season appearance with a goal is not a regression label.
        tr = labelled_training()
        used = {t["player_id"] for t in tr.targets if target_group(t) in GROUPS}
        self.assertEqual(used, {1, 2, 3, 6, 7})
        self.assertNotIn(4, used)

    def test_verified_labels_only_removes_every_past_season_regression_label(self):
        tr, counts = fa.relabel(labelled_training(), "verified_labels_only_v1")
        used = {t["player_id"] for t in tr.targets if target_group(t) in GROUPS}
        self.assertEqual(used, {1, 2})
        self.assertEqual(counts["past_season_removed"], 5)

    def test_historical_labels_v1_uses_assumed_position_points_and_drops_players_without_one(self):
        tr, counts = fa.relabel(labelled_training(), "historical_labels_v1")
        t = by_player(tr)
        used = {p for p, x in t.items() if target_group(x) in GROUPS}
        self.assertEqual(used, {1, 2, 3, 4})
        self.assertEqual(t[4]["target_points"], 9.0)
        self.assertTrue(t[4]["label_policy"].endswith("provisional_assumed_position"))
        self.assertEqual(counts, {"season12_unchanged": 2, "unchanged": 1, "provisional_label_used": 1,
                                  "excluded_no_assumed_position": 3})

    def test_keep_variant_keeps_players_without_assumed_position(self):
        tr, _ = fa.relabel(labelled_training(), "historical_labels_v1_keep")
        used = {t["player_id"] for t in tr.targets if target_group(t) in GROUPS}
        self.assertEqual(used, {1, 2, 3, 4, 6, 7})

    def test_unknown_policy_and_input_immutability(self):
        tr = labelled_training()
        snapshot = [dict(t) for t in tr.targets]
        fa.relabel(tr, "historical_labels_v1")
        self.assertEqual([dict(t) for t in tr.targets], snapshot)
        with self.assertRaises(ValueError):
            fa.relabel(tr, "made_up")

    def test_variant_models_keep_the_registered_configuration(self):
        for name, (base, policy) in fa.VARIANTS.items():
            model = fa.LabelPolicyGB(base, policy)
            self.assertEqual(model.config, EXPERIMENTS[base])
            self.assertEqual(model.name, name)
            self.assertIn(policy, model.version)

    def test_label_distribution_reports_what_the_model_trained_on(self):
        tr = labelled_training()
        orig = fa.label_distribution(tr, fa.GradientBoosting(EXPERIMENTS["gb_v4"]))
        fixed = fa.label_distribution(tr, fa.LabelPolicyGB("gb_v4", "historical_labels_v1"))
        self.assertEqual(orig["past"]["goal_share_appeared"], 0)
        self.assertGreater(fixed["past"]["goal_share_appeared"], 0)
        self.assertEqual(fixed["season12"], orig["season12"])
        two = fa.label_distribution(tr, fa.LabelPolicyGB("gb_v4_two_stage", "historical_labels_v1"))
        self.assertEqual(two["past"]["rows"], two["past"]["appeared"])


class DiagnosticsTest(unittest.TestCase):
    def test_censoring_summary_and_quality_checks(self):
        tr = labelled_training()
        past = [dict(t, minutes=90, clean_sheet_60=False) for t in tr.targets if t["season_id"] == 8]
        summary = fa.censoring_summary(past)["8"]
        self.assertEqual(summary["reconstructed_rules_unverified"]["goal_share"], 0)
        self.assertEqual(summary["provisional_assumed_position"]["goal_share"], 1)
        feats = [dict(r, team_id=1) for r in tr.features]
        targets = [dict(t, in_feature_universe=True) for t in tr.targets]
        q = fa.quality_checks(feats + [feats[0]], targets)
        self.assertEqual(q["duplicate_feature_keys"], 1)
        self.assertEqual(q["duplicate_target_keys"], 0)

    def test_realistic_set_and_metrics(self):
        ids = list(range(1, 61))
        pos = {i: ("GK", "DEF", "MID", "FWD")[i % 4] for i in ids}
        preds = {m: {i: float(i) for i in ids} for m in fa.ADVANCED}
        real = fa.realistic_set(preds, ids, pos)
        self.assertEqual(len(real), 8 + 15 + 15 + 12)  # capped by the 15 players per position
        results = {i: {"target_points": float(i % 12), "appeared": True} for i in ids}
        m = fa.variant_metrics(preds["gb_v4"], ids, results, pos, real)
        self.assertEqual(m["n"], 60)
        self.assertGreaterEqual(m["high_scorers_in_own_top_k"], 0)

    def test_research_module_is_not_imported_by_the_application(self):
        root = os.path.join(os.path.dirname(__file__), "..", "app")
        for dirpath, _, files in os.walk(root):
            for f in files:
                if f.endswith(".py") and f not in ("feature_audit.py", "final_feature_evaluation.py", "event_v4_research.py"):
                    with open(os.path.join(dirpath, f), encoding="utf-8") as fh:
                        self.assertNotIn("feature_audit", fh.read(), f)


if __name__ == "__main__":
    unittest.main()
