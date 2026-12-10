"""Exact appearance / points-given-appearance error decomposition."""
import random
import unittest

from app.prediction.error_decomposition import decompose, decompose_predictions, summarize


class Identity(unittest.TestCase):
    def check(self, p, appeared, mu, actual, predicted=None):
        predicted = p * mu if predicted is None else predicted
        d = decompose(predicted, p, appeared, mu, actual)
        self.assertAlmostEqual(d.total, predicted - actual, places=12)
        self.assertAlmostEqual(d.appearance + d.conditional + d.model_gap, predicted - actual, places=12)
        self.assertAlmostEqual(d.residual, 0.0, places=12)
        return d

    def test_appearance_with_points(self):
        d = self.check(0.8, True, 5.0, 9)
        self.assertAlmostEqual(d.appearance, -1.0)  # (0.8 - 1) * 5
        self.assertAlmostEqual(d.conditional, -4.0)  # 5 - 9
        self.assertEqual(d.model_gap, 0.0)

    def test_non_appearance(self):
        d = self.check(0.7, False, 4.0, 0)
        self.assertAlmostEqual(d.appearance, 2.8)
        self.assertEqual(d.conditional, 0.0)

    def test_zero_point_appearance(self):
        d = self.check(0.5, True, 2.0, 0)
        self.assertAlmostEqual(d.appearance, -1.0)
        self.assertAlmostEqual(d.conditional, 2.0)

    def test_negative_points(self):
        d = self.check(0.9, True, 3.0, -2)
        self.assertAlmostEqual(d.appearance, -0.3)
        self.assertAlmostEqual(d.conditional, 5.0)

    def test_non_appearance_with_points_keeps_the_identity(self):
        # Not expected in Sport5 data, but the corrected identity holds; the old a * (mu - y) form would not.
        d = self.check(0.6, False, 3.0, 2)
        self.assertAlmostEqual(d.conditional, -2.0)
        old_conditional = 0.0 * (3.0 - 2)
        self.assertNotAlmostEqual(d.appearance + old_conditional, 0.6 * 3.0 - 2)

    def test_model_gap_is_explicit(self):
        d = self.check(0.5, True, 4.0, 3, predicted=2.5)
        self.assertAlmostEqual(d.model_gap, 0.5)

    def test_rejects_invalid_inputs(self):
        with self.assertRaises(ValueError):
            decompose(1.0, 1.5, True, 1.0, 1)
        with self.assertRaises(ValueError):
            decompose(float("nan"), 0.5, True, 1.0, 1)


class Squares(unittest.TestCase):
    def test_mean_square_includes_cross_terms(self):
        rng = random.Random(7)
        parts, rows = [], []
        for _ in range(500):
            p, mu, a = rng.random(), rng.uniform(0, 6), rng.random() < 0.6
            y = rng.randint(-3, 15) if a else 0
            parts.append(decompose(p * mu, p, a, mu, y))
        s = summarize(parts)
        recomposed = (s["mean_square_appearance"] + s["mean_square_conditional"] + s["mean_square_model_gap"]
                      + s["cross_appearance_conditional"] + s["cross_appearance_model_gap"] + s["cross_conditional_model_gap"])
        self.assertAlmostEqual(recomposed, s["mse"], places=9)
        self.assertNotAlmostEqual(s["cross_appearance_conditional"], 0.0, places=3)
        self.assertAlmostEqual(s["mse_with_perfect_appearance"], s["mean_square_conditional"], places=9)

    def test_identity_violation_is_detected(self):
        from app.prediction.error_decomposition import Decomposition
        with self.assertRaises(ArithmeticError):
            summarize([Decomposition(total=1.0, appearance=0.2, conditional=0.2, model_gap=0.0)])


class Predictions(unittest.TestCase):
    def test_frozen_rows_and_oracles(self):
        preds = {1: {"expected_points": 2.0, "appearance_probability": 0.5, "points_given_appearance": 4.0},
                 2: {"expected_points": 0.9, "appearance_probability": 0.3, "points_given_appearance": 3.0}}
        outcomes = {1: (True, 6), 2: (False, 0)}
        s = decompose_predictions(preds, outcomes, [1, 2])
        self.assertTrue(s["decomposable"])
        self.assertAlmostEqual(s["mse"], ((2.0 - 6) ** 2 + 0.9 ** 2) / 2)
        # perfect appearance: errors (4 - 6) and 0
        self.assertAlmostEqual(s["mse_with_perfect_appearance"], (4.0 + 0.0) / 2)
        # perfect points given appearance: player 1 -> 0.5 * 6 - 6 = -3; player 2 unchanged 0.9
        self.assertAlmostEqual(s["mse_with_perfect_points_given_appearance"], (9.0 + 0.81) / 2)

    def test_model_without_appearance_probability_is_not_decomposed(self):
        preds = {1: {"expected_points": 2.0, "appearance_probability": None, "points_given_appearance": None}}
        self.assertEqual(decompose_predictions(preds, {1: (True, 3)}, [1]), {"decomposable": False, "n": 1})


if __name__ == "__main__":
    unittest.main()
