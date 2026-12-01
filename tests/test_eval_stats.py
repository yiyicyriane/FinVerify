"""Offline tests for eval/stats.py against textbook values and hand-made records."""

import unittest

from eval import rules as R
from eval import stats as S


def row(filing, ratio, correct, pred=1.0, gt=1.0):
    return {"filing_id": filing, "ratio": ratio, "verdict": "correct" if correct else "wrong_value",
            "status": "ok", "predicted_ratio": pred, "ground_truth_status": "available",
            "ground_truth_ratio": gt}


class StatsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = R.load_rules()

    def test_constants_match_the_locked_rules(self):
        st = self.rules.raw["statistics"]
        self.assertIn(", ".join(f"{x} vs {y}" for x, y in S.PAIRS), st["paired_test"])
        self.assertIn(f"{S.BOOTSTRAP_DRAWS} draws, seed {S.BOOTSTRAP_SEED}", st["cluster_bootstrap"])
        self.assertIn("95%", st["confidence_interval"])
        self.assertIn(S.EXPLORATORY_TOLERANCE, self.rules.sensitivity)

    def test_wilson_textbook_values(self):
        lo, hi = S.wilson(5, 10)
        self.assertAlmostEqual(lo, 0.2366, places=4)
        self.assertAlmostEqual(hi, 0.7634, places=4)
        lo, hi = S.wilson(10, 10)
        self.assertAlmostEqual(lo, 0.7225, places=4)
        self.assertEqual(hi, 1.0)
        self.assertEqual(S.wilson(0, 0), (None, None))
        lo1, hi1 = S.wilson(49, 52)
        lo2, hi2 = S.wilson(3, 52)
        self.assertAlmostEqual(lo1, 1 - hi2)
        self.assertAlmostEqual(hi1, 1 - lo2)

    def test_mcnemar_exact(self):
        self.assertEqual(S.mcnemar_exact(0, 0), 1.0)
        self.assertEqual(S.mcnemar_exact(0, 1), 1.0)
        self.assertAlmostEqual(S.mcnemar_exact(0, 8), 2 / 256)
        self.assertAlmostEqual(S.mcnemar_exact(0, 7), 2 / 128)
        self.assertAlmostEqual(S.mcnemar_exact(3, 4), 1.0)
        self.assertAlmostEqual(S.mcnemar_exact(1, 9), 2 * 11 / 1024)
        self.assertEqual(S.mcnemar_exact(9, 1), S.mcnemar_exact(1, 9))

    def test_paired(self):
        x = [row("F1", "r", True), row("F2", "r", True), row("F3", "r", False)]
        y = [row("F1", "r", True), row("F2", "r", False), row("F3", "r", False)]
        p = S.paired(x, y, self.rules)
        self.assertEqual((p["only_x_correct"], p["only_y_correct"], p["n"]), (1, 0, 3))
        self.assertAlmostEqual(p["difference"], 1 / 3)
        with self.assertRaises(ValueError):
            S.paired(x, y[:2], self.rules)

    def test_paired_at_another_tolerance_rescores(self):
        x = [row("F1", "r", True, pred=1.005)]  # 0.5% off: correct at 1%, wrong at 0.1%
        y = [row("F1", "r", True)]
        self.assertEqual(S.paired(x, y, self.rules)["only_y_correct"], 0)
        self.assertEqual(S.paired(x, y, self.rules, tolerance=0.001)["only_y_correct"], 1)

    def test_cluster_bootstrap(self):
        company_of = {"AAA_1": "AAA", "AAA_2": "AAA", "BBB_1": "BBB", "CCC_1": "CCC"}
        rows = {"X": [row(f, "r", True) for f in company_of],
                "Y": [row(f, "r", f != "BBB_1") for f in company_of]}
        out = S.cluster_bootstrap(rows, company_of, self.rules, versions=["X", "Y"], pairs=[("X", "Y")],
                                  draws=2000)
        self.assertEqual(out["clusters"], 3)
        self.assertEqual(out["accuracy"]["X"], (1.0, 1.0))
        lo, hi = out["accuracy"]["Y"]
        self.assertLess(lo, 0.75)
        self.assertEqual(hi, 1.0)
        again = S.cluster_bootstrap(rows, company_of, self.rules, versions=["X", "Y"], pairs=[("X", "Y")],
                                    draws=2000)
        self.assertEqual(out, again)  # fixed seed

    def test_compute_shape(self):
        company_of = {"AAA_1": "AAA", "BBB_1": "BBB"}
        rows = {v: [row(f, r, True) for f in company_of for r in ("r1", "r2")] for v in ("A", "B", "C")}
        out = S.compute(rows, company_of, self.rules, versions=["A", "B", "C"], ratios=["r1", "r2"])
        self.assertEqual(set(out["comparisons"]), {"A vs C", "B vs C", "A vs B"})
        self.assertEqual(out["comparisons"]["A vs C"]["mcnemar_p"], 1.0)
        self.assertEqual(out["versions"]["A"]["per_ratio"]["r1"]["n"], 2)
        self.assertEqual(out["exploratory"]["note"], "not pre-specified; exploratory only")


if __name__ == "__main__":
    unittest.main()
