"""Offline tests for the locked scoring rules (eval/rules.py). Hand-made numbers only:
nothing here scores the real test-split predictions."""

import json
import math
import re
import unittest

import agent.records
from eval import rules as R
from tests.helpers import CLEANED_DIR, ROOT


class ToleranceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = R.load_rules()

    def test_locked_values(self):
        self.assertEqual(self.rules.version, "v1.1")
        change = self.rules.raw["changes"][-1]
        self.assertEqual(change["version"], "v1.1")
        self.assertTrue(change["after_seeing_results"])
        self.assertFalse(change["affects_headline_accuracy"])
        self.assertEqual(self.rules.relative, 0.01)
        self.assertEqual(self.rules.near_zero_threshold, 0.01)
        self.assertEqual(self.rules.absolute_when_near_zero, 0.0001)
        self.assertEqual(self.rules.period_max_days, 7)

    def test_one_percent_is_inclusive(self):
        self.assertTrue(R.within_tolerance(2.02, 2.0, self.rules))     # exactly 1%
        self.assertTrue(R.within_tolerance(1.98, 2.0, self.rules))
        self.assertFalse(R.within_tolerance(2.0201, 2.0, self.rules))  # 1.005%

    def test_negative_ratio(self):  # e.g. ROE with negative equity
        self.assertTrue(R.within_tolerance(-0.2525, -0.25, self.rules))
        self.assertFalse(R.within_tolerance(0.25, -0.25, self.rules))

    def test_near_zero_uses_absolute_error(self):
        self.assertTrue(R.within_tolerance(0.0050999, 0.005, self.rules))  # 2% relative, abs < 0.0001
        self.assertFalse(R.within_tolerance(0.0052, 0.005, self.rules))
        self.assertTrue(R.within_tolerance(0.00005, 0.0, self.rules))

    def test_no_jump_at_near_zero_boundary(self):
        just_below, at = 0.01 - 1e-9, 0.01
        self.assertTrue(R.within_tolerance(at + 0.0001, at, self.rules))
        self.assertTrue(R.within_tolerance(just_below + 0.0001, just_below, self.rules))
        self.assertFalse(R.within_tolerance(at + 0.00011, at, self.rules))
        self.assertFalse(R.within_tolerance(just_below + 0.00011, just_below, self.rules))

    def test_no_rescaling(self):
        self.assertFalse(R.within_tolerance(25.0, 0.25, self.rules))

    def test_missing_or_non_finite_prediction_is_wrong(self):
        for pred in (None, math.nan, math.inf, "0.25", True):
            self.assertFalse(R.within_tolerance(pred, 0.25, self.rules), pred)

    def test_ground_truth_must_be_a_number(self):
        with self.assertRaises(ValueError):
            R.within_tolerance(1.0, None, self.rules)

    def test_sensitivity_override(self):
        self.assertFalse(R.within_tolerance(1.04, 1.0, self.rules))
        self.assertTrue(R.within_tolerance(1.04, 1.0, self.rules, relative=0.05))
        self.assertFalse(R.within_tolerance(1.0009 + 0.001, 1.0, self.rules, relative=0.001))
        self.assertEqual(self.rules.sensitivity, (0.001, 0.005, 0.01, 0.02, 0.05))

    def test_errors(self):
        self.assertAlmostEqual(R.relative_error(1.1, 1.0), 0.1)
        self.assertAlmostEqual(R.absolute_error(1.1, 1.0), 0.1)
        self.assertEqual(R.relative_error(0.0, 0.0), 0.0)
        self.assertEqual(R.relative_error(0.1, 0.0), math.inf)


class VerdictTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = R.load_rules()

    def v(self, status, pred, gt_status="available", gt=0.5):
        return R.verdict(status, pred, gt_status, gt, self.rules)

    def test_value_statuses(self):
        self.assertEqual(self.v("ok", 0.502), "correct")
        self.assertEqual(self.v("ok", 0.6), "wrong_value")
        self.assertEqual(self.v("ok", None), "wrong_value")
        self.assertEqual(self.v("low_confidence_negative_equity", -0.25, gt=-0.25), "correct")

    def test_other_categories(self):
        self.assertEqual(self.v("undefined_division", None), "wrong_value")
        for s in ("missing_input", "unit_mismatch"):
            self.assertEqual(self.v(s, None), "abstained")
        for s in ("parse_failure", "truncated", "refusal", "api_error", "no_tool_call"):
            self.assertEqual(self.v(s, None), "pipeline_failure")
        self.assertEqual(self.v("leak_check_failed", None), "preprocessing_failure")

    def test_ground_truth_not_available(self):
        for gt_status in ("mapping_unavailable", "ambiguous_context", "fetch_failed", "not_applicable"):
            self.assertEqual(self.v("ok", 0.5, gt_status=gt_status, gt=None), "not_evaluable")

    def test_unknown_status_stops(self):
        with self.assertRaises(R.UnknownStatus):
            self.v("something_new", 0.5)

    def test_every_status_the_agents_can_emit_has_a_rule(self):
        documented = set(re.findall(r"^  ([a-z_]+)\s{2,}", agent.records.__doc__, flags=re.M))
        self.assertIn("ok", documented)
        self.assertEqual(documented - set(self.rules.status_category), set())

    def test_every_status_in_committed_results_has_a_rule(self):
        seen = set()
        for path in (ROOT / "results").glob("*/predictions.jsonl"):
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    seen.add(json.loads(line)["status"])
        self.assertTrue(seen)
        self.assertEqual(seen - set(self.rules.status_category), set())


class ToyAndItemTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = R.load_rules()

    def test_toy_check(self):
        self.assertTrue(R.toy_correct(None, None, self.rules))      # e.g. ZEROCL current ratio
        self.assertFalse(R.toy_correct(0.0, None, self.rules))
        self.assertTrue(R.toy_correct(2.0, 2.0, self.rules))
        self.assertFalse(R.toy_correct(None, 2.0, self.rules))

    def test_disclosed_scale(self):
        self.assertEqual(R.disclosed_scale("(In millions, except number of shares, which are "
                                           "reflected in thousands, and par value)"), "millions")
        self.assertEqual(R.disclosed_scale("(Dollars in millions)"), "millions")
        self.assertEqual(R.disclosed_scale("(In thousands)"), "thousands")
        self.assertEqual(R.disclosed_scale("(In U.S. dollars)"), "units")
        self.assertIsNone(R.disclosed_scale(None))
        self.assertIsNone(R.disclosed_scale("  "))

    def test_every_cleaned_statement_has_a_readable_scale(self):
        files = sorted(CLEANED_DIR.glob("*.json"))
        self.assertTrue(files)
        for path in files:
            doc = json.loads(path.read_text(encoding="utf-8"))
            for name, statement in doc["statements"].items():
                self.assertIn(R.disclosed_scale(statement.get("unit_note")),
                              ("units", "thousands", "millions", "billions"), f"{path.name} {name}")

    def test_item_value(self):
        gt = 173_857_000_000
        self.assertTrue(R.item_value_correct(173_857 * 1e6, gt, "millions"))
        self.assertTrue(R.item_value_correct(gt + 400_000, gt, "millions"))
        self.assertFalse(R.item_value_correct(gt + 1_000_000, gt, "millions"))
        self.assertFalse(R.item_value_correct(173_857 * 1e3, gt, "millions"))  # scale error
        self.assertFalse(R.item_value_correct(None, gt, "millions"))
        with self.assertRaises(ValueError):
            R.item_value_correct(gt, gt, "lakhs")

    def test_period_label(self):
        self.assertTrue(R.period_label_matches("2026-09-26", "2026-09-26", self.rules))
        self.assertTrue(R.period_label_matches("2026-09-30", "2026-09-26", self.rules))
        self.assertFalse(R.period_label_matches("2025-09-27", "2026-09-26", self.rules))
        self.assertFalse(R.period_label_matches(None, "2026-09-26", self.rules))
        self.assertFalse(R.period_label_matches("FY2026", "2026-09-26", self.rules))


if __name__ == "__main__":
    unittest.main()
