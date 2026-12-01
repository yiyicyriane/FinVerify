"""Offline tests for eval/error_taxonomy.py: formula check, automatic labels,
secondary metrics and the annotation sheet. Toy filing cases with deliberate
mistakes; no real test-split data."""

import csv
import tempfile
import unittest
from pathlib import Path

from eval import error_taxonomy as T
from eval import rules as R
from eval import verifier as V
from tests.test_eval_verifier import set_item, toy_case


class TaxonomyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = R.load_rules()

    def verified(self, pred, gt, filing):
        return V.verify_record(pred, gt, filing, self.rules)

    def test_alternatives_match_the_locked_rules(self):
        locked = self.rules.raw["formula"]["alternative_definitions"]
        self.assertEqual({r: set(v) for r, v in locked.items()},
                         {r: set(v) for r, v in T.ALTERNATIVES.items()})
        self.assertEqual(T.TAXONOMY, self.rules.raw["error_taxonomy"]["labels"])
        self.assertEqual(T.SEPARATE, self.rules.raw["error_taxonomy"]["tracked_separately"])

    def test_formula_check(self):
        row = self.verified(*toy_case("roe"))  # 50 / ((200 + 300) / 2) = 0.2
        self.assertEqual(T.formula_check(row, self.rules)["result"], "consistent")
        self.assertEqual(T.formula_check(dict(row, predicted_ratio=50 / 300), self.rules)["result"],
                         "formula_definition")  # ending equity only
        self.assertEqual(T.formula_check(dict(row, predicted_ratio=0.23), self.rules)["result"], "arithmetic")
        self.assertEqual(T.formula_check(dict(row, predicted_ratio=None), self.rules)["result"], "no_value")
        pred, gt, filing = toy_case("roe")
        set_item(pred, "equity_end", value_reported=None, status="not_found")
        self.assertEqual(T.formula_check(self.verified(pred, gt, filing), self.rules)["result"], "not_checkable")

    def labels(self, pred, gt, filing):
        return T.prelabel(self.verified(pred, gt, filing), self.rules)

    def test_prior_year_number(self):
        pred, gt, filing = toy_case("roe")
        set_item(pred, "equity_end", value_reported=200)
        pred["predicted_ratio"] = 50 / 200
        self.assertEqual(self.labels(pred, gt, filing)["labels"], ["period_selection"])

    def test_scale_error(self):
        pred, gt, filing = toy_case("roa")
        set_item(pred, "net_income", scale="thousands")
        pred["predicted_ratio"] = 0.05 / 500
        p = self.labels(pred, gt, filing)
        self.assertIn("unit_scale", p["labels"])
        self.assertNotIn("concept_mapping", p["labels"])

    def test_wrong_line_item(self):
        pred, gt, filing = toy_case("roa")
        set_item(pred, "net_income", value_reported=70)  # Operating income, cited as "Net income"
        pred["predicted_ratio"] = 70 / 500
        p = self.labels(pred, gt, filing)
        self.assertEqual(p["labels"], ["concept_mapping"])
        self.assertIn("number_not_in_cited_row", p["flags"])
        self.assertIn("number is in 'Operating income'", p["notes"])

    def test_number_that_is_nowhere(self):
        pred, gt, filing = toy_case("gross_profit_margin")
        set_item(pred, "cost_of_revenue", value_reported=612)
        pred["predicted_ratio"] = (1000 - 612) / 1000
        self.assertEqual(self.labels(pred, gt, filing)["labels"], ["localization", "hallucinated_number"])

    def test_arithmetic_error_with_right_inputs(self):
        pred, gt, filing = toy_case("gross_profit_margin")
        pred["predicted_ratio"] = 0.42  # inputs give 0.4
        p = self.labels(pred, gt, filing)
        self.assertEqual(p["labels"], ["arithmetic"])
        self.assertEqual(p["formula_check"], "arithmetic")

    def test_abstention(self):
        pred, gt, filing = toy_case("current_ratio")
        pred.update(status="missing_input", predicted_ratio=None)
        set_item(pred, "current_assets", value_reported=None, status="not_found")
        self.assertEqual(self.labels(pred, gt, filing)["labels"], ["abstention"])

    def test_secondary_metrics(self):
        good = self.verified(*toy_case("roe"))
        pred, gt, filing = toy_case("roe")
        set_item(pred, "equity_end", value_reported=200)
        pred["predicted_ratio"] = 50 / 200
        bad = self.verified(pred, gt, filing)
        s = T.secondary_metrics([good, bad], self.rules)
        self.assertEqual(s["items_required"], 6)
        self.assertAlmostEqual(s["extraction_accuracy"], 5 / 6)
        self.assertAlmostEqual(s["period_selection_accuracy"], 5 / 6)
        self.assertEqual(s["grounding_rate"], 1.0)
        self.assertEqual(s["formula_checks"], {"consistent": 2})
        self.assertEqual(s["own_input_deviation_max"], 0.0)

    def test_rounding_bound(self):
        self.assertAlmostEqual(T.rounding_bound(0.6143), 0.00005)
        self.assertAlmostEqual(T.rounding_bound(1.4225673479491567), 0.5e-16)
        self.assertAlmostEqual(T.rounding_bound(0.25), 0.005)

    def test_deviation_beyond_rounding(self):
        pred, gt, filing = toy_case("gross_profit_margin")  # inputs give exactly 0.4
        pred["predicted_ratio"] = 0.40000004   # 1e-5 % off: tiny, not counted
        a = self.verified(pred, gt, filing)
        pred, gt, filing = toy_case("gross_profit_margin")
        pred["predicted_ratio"] = 0.4012       # 0.3% off with 4 decimals: beyond rounding
        b = self.verified(pred, gt, filing)
        s = T.secondary_metrics([a, b], self.rules)
        self.assertEqual(s["own_input_deviation_over_0.1pct"], 1)
        self.assertEqual(s["own_input_deviation_over_0.1pct_beyond_rounding"], 1)

    def test_cases_groups(self):
        good = self.verified(*toy_case("roe"))
        pred, gt, filing = toy_case("current_ratio")
        set_item(pred, "current_assets", source_label="Liquid assets total")
        hidden = self.verified(pred, gt, filing)
        pred, gt, filing = toy_case("gross_profit_margin")
        pred["predicted_ratio"] = 0.42
        wrong = self.verified(pred, gt, filing)
        cases = T.build_cases([good, hidden, wrong], self.rules)
        self.assertEqual([c["group"] for c in cases], ["hidden_error", "agent_failure"])
        self.assertEqual(cases[0]["evidence_flags"], "cited_label_not_found;number_not_in_cited_row")


class SheetTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "error_labels.csv"
        self.cases = [{"case_id": "A|X|roa|r1", "group": "agent_failure", "version": "A", "filing_id": "X",
                       "ratio": "roa", "auto_labels": "concept_mapping"},
                      {"case_id": "B|X|roa|r1", "group": "agent_failure", "version": "B", "filing_id": "X",
                       "ratio": "roa", "auto_labels": "arithmetic"}]

    def tearDown(self):
        self.dir.cleanup()

    def edit(self, case_id, **changes):
        with open(self.path, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        for r in rows:
            if r["case_id"] == case_id:
                r.update(changes)
        with open(self.path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=T.CSV_COLUMNS)
            w.writeheader()
            w.writerows(rows)

    def test_person_labels_survive_reruns_and_win(self):
        T.write_sheet(self.path, self.cases)
        self.edit("A|X|roa|r1", human_labels="period_selection; unit_scale", reviewer="Reviewer")
        rows = T.write_sheet(self.path, self.cases)  # re-run
        a = next(r for r in rows if r["case_id"] == "A|X|roa|r1")
        self.assertEqual((a["human_labels"], a["reviewer"]), ("period_selection; unit_scale", "Reviewer"))
        self.assertEqual(a["auto_labels"], "concept_mapping")
        s = T.taxonomy_summary(rows, ["A", "B"])["agent_failure"]
        self.assertEqual(s["A"], {"cases": 1, "confirmed": 1, "labels": {"period_selection": 1, "unit_scale": 1}})
        self.assertEqual(s["B"], {"cases": 1, "confirmed": 0, "labels": {"arithmetic": 1}})

    def test_vanished_case_is_kept_as_stale(self):
        T.write_sheet(self.path, self.cases)
        self.edit("B|X|roa|r1", human_labels="arithmetic", reviewer="Reviewer")
        rows = T.write_sheet(self.path, self.cases[:1])
        b = next(r for r in rows if r["case_id"] == "B|X|roa|r1")
        self.assertEqual((b["group"], b["human_labels"]), ("stale", "arithmetic"))

    def test_typo_in_a_label_stops(self):
        T.write_sheet(self.path, self.cases)
        self.edit("A|X|roa|r1", human_labels="concept_maping")
        with self.assertRaises(ValueError):
            T.write_sheet(self.path, self.cases)


if __name__ == "__main__":
    unittest.main()
