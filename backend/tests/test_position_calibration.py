import unittest

from app.prediction.position_calibration import Residual, fit


def res(round_id, pos, pred, actual, appeared=True, p=None, mu=None):
    return Residual(round_id, pos, pred, actual, appeared, p, mu)


class FitTests(unittest.TestCase):
    def test_none_leaves_predictions_unchanged(self):
        cal = fit([res(1, "FWD", 1.0, 5.0)], "none", decomposed=False)
        self.assertEqual(cal.apply("FWD", 1.7), 1.7)
        self.assertEqual(cal.params, {})

    def test_additive_undecomposed(self):
        cal = fit([res(1, "FWD", 1.0, 3.0), res(1, "FWD", 2.0, 2.0), res(1, "MID", 1.0, 1.0)], "additive", decomposed=False)
        self.assertAlmostEqual(cal.params["FWD"], 1.0)
        self.assertAlmostEqual(cal.params["MID"], 0.0)
        self.assertAlmostEqual(cal.apply("FWD", 1.5), 2.5)
        self.assertEqual(cal.apply("GK", 1.5), 1.5)  # no parameter: unchanged

    def test_decomposed_uses_appeared_conditional_points_and_keeps_probability(self):
        rows = [res(1, "FWD", 1.0, 4.0, True, p=0.5, mu=2.0), res(1, "FWD", 1.0, 0.0, False, p=0.5, mu=2.0)]
        add = fit(rows, "additive", decomposed=True)
        self.assertAlmostEqual(add.params["FWD"], 2.0)  # the non-appearance is not a conditional residual
        self.assertAlmostEqual(add.apply("FWD", 1.0, p=0.5, mu=2.0), 0.5 * 4.0)
        mult = fit(rows, "multiplicative", decomposed=True)
        self.assertAlmostEqual(mult.params["FWD"], 2.0)
        self.assertAlmostEqual(mult.apply("FWD", 1.0, p=0.25, mu=2.0), 0.25 * 4.0)
        with self.assertRaises(ValueError):
            add.apply("FWD", 1.0)

    def test_multiplicative_without_positive_denominator_is_not_fitted(self):
        cal = fit([res(1, "DEF", 0.0, 2.0), res(1, "DEF", -0.5, 1.0)], "multiplicative", decomposed=False)
        self.assertNotIn("DEF", cal.params)

    def test_shrinkage_needs_two_rounds(self):
        cal = fit([res(1, "FWD", 1.0, 3.0)], "shrinkage", decomposed=False)
        self.assertEqual(cal.params, {})

    def test_shrinkage_is_between_zero_and_raw(self):
        rows = []
        for r, (f, m) in enumerate([(2.0, 0.1), (1.6, -0.1), (2.4, 0.0)], start=1):
            rows += [res(r, "FWD", 1.0, 1.0 + f), res(r, "MID", 1.0, 1.0 + m), res(r, "DEF", 1.0, 1.0), res(r, "GK", 1.0, 1.0)]
        cal = fit(rows, "shrinkage", decomposed=False)
        raw = cal.support["FWD"]["raw"]
        self.assertAlmostEqual(raw, 2.0)
        self.assertTrue(0.0 <= cal.params["FWD"] <= raw)
        self.assertTrue(abs(cal.params["MID"]) < 0.1)

    def test_future_residuals_are_refused(self):
        rows = [res(285, "FWD", 1.0, 2.0), res(287, "FWD", 1.0, 2.0)]
        with self.assertRaises(ValueError):
            fit(rows, "additive", decomposed=False, before_round=287)
        with self.assertRaises(ValueError):
            fit(rows, "additive", decomposed=False, before_round=286)
        self.assertEqual(fit(rows[:1], "additive", decomposed=False, before_round=286).training_rounds, (285,))

    def test_unknown_method(self):
        with self.assertRaises(ValueError):
            fit([], "isotonic", decomposed=False)


class IsolationTests(unittest.TestCase):
    def test_not_imported_by_the_prediction_pipeline(self):
        from pathlib import Path
        app = Path(__file__).resolve().parents[1] / "app"
        users = [p.name for p in app.rglob("*.py") if "position_calibration" in p.read_text(encoding="utf-8")
                 and not p.name.startswith("position_calibration")]
        self.assertEqual(users, [])


if __name__ == "__main__":
    unittest.main()
