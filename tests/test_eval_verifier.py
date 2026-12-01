"""Offline tests for eval/verifier.py and eval/metrics.py.

The verifier is exercised on the toy filing TOY-SIMPLE with its hand-written answer
key (experiments/toy_filings/expected.json) turned into a ground-truth record, then
with deliberate mistakes. The metrics are exercised on small hand-made rows.
The only real-data check is the oracle: D must score 100% on the headline set.
"""

import copy
import json
import unittest

from agent.normalize import enrich_items
from agent.schemas import INPUT_CONCEPT, SCALE_FACTOR
from eval import rules as R
from eval import verifier as V
from eval.metrics import render_markdown, summarize
from tests.helpers import ROOT, TOY_DIR, load_json

TOY = "TOY-SIMPLE_2025-12-31_10K"


def toy_case(ratio: str):
    """(prediction, ground-truth record, filing) for one toy ratio, all correct."""
    key = load_json(TOY_DIR / "expected.json")[TOY][ratio]
    filing = load_json(TOY_DIR / f"{TOY}.json")
    inputs = [{"input": name, "concept": INPUT_CONCEPT[name],
               "value": it["value_reported"] * SCALE_FACTOR[it["scale"]],
               "period_end": it["period_end"], "tag_used": "ToyTag", "status": "available"}
              for name, it in key["items"].items()]
    gt = {"filing_id": TOY, "ratio": ratio, "inputs": inputs,
          "ground_truth_status": "available", "ground_truth_ratio": key["expected_ratio"]}
    pred = {"version": "B", "filing_id": TOY, "company": "TOY", "ratio": ratio, "split": "test",
            "repeat_idx": 1, "run_id": "unit", "status": "ok", "predicted_ratio": key["expected_ratio"],
            "items": enrich_items(copy.deepcopy(key["items"]))}
    return pred, gt, filing


def set_item(pred, name, **changes):
    raw = {k: v for k, v in pred["items"][name].items() if k not in ("concept", "value_usd")}
    raw.update(changes)
    pred["items"][name] = enrich_items({name: raw})[name]


class VerifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = R.load_rules()

    def verify(self, pred, gt, filing):
        return V.verify_record(pred, gt, filing, self.rules)

    def test_correct_answer_is_verified_with_full_trail(self):
        for ratio in ("current_ratio", "gross_profit_margin", "roa", "roe"):
            out = self.verify(*toy_case(ratio))
            self.assertEqual(out["verdict"], "correct", ratio)
            self.assertEqual(out["verification_status"], "verified", ratio)
            for item in out["items"]:
                self.assertTrue(item["item_correct"], (ratio, item["input"]))
                self.assertEqual(item["trail"]["label_match"], "exact")
                self.assertTrue(item["trail"]["same_cell_as_truth"])
                self.assertEqual(item["trail"]["cited_row_offsets"], [item["ground_truth"]["expected_offset"]])

    def test_prior_year_number_is_a_period_error(self):
        pred, gt, filing = toy_case("roe")
        set_item(pred, "equity_end", value_reported=200)  # 2024 column, labelled as 2025
        pred["predicted_ratio"] = 50 / 200
        out = self.verify(pred, gt, filing)
        self.assertEqual(out["verification_status"], "mismatch")
        item = next(i for i in out["items"] if i["input"] == "equity_end")
        self.assertFalse(item["checks"]["value_correct"])
        self.assertTrue(item["checks"]["period_label_correct"])
        self.assertFalse(item["checks"]["period_correct"])
        self.assertEqual(item["checks"]["period_basis"], "column")
        self.assertTrue(item["trail"]["other_year_value"])
        self.assertTrue(item["trail"]["in_cited_row"])

    def test_right_column_with_a_wrong_date_is_not_a_period_error(self):
        # rules v1.1, the HD case: header says "Fiscal 2024", model guesses the date
        pred, gt, filing = toy_case("roe")
        set_item(pred, "net_income", period_end="2025-02-01")
        out = self.verify(pred, gt, filing)
        self.assertEqual(out["verification_status"], "verified")
        item = next(i for i in out["items"] if i["input"] == "net_income")
        self.assertFalse(item["checks"]["period_label_correct"])
        self.assertTrue(item["checks"]["period_correct"])
        self.assertTrue(item["item_correct"])
        s = summarize([out], self.rules, selected_filings={TOY: "TOY"}, gt_status={(TOY, "roe"): "available"},
                      versions=["B"], ratios=["roe"])
        self.assertEqual(s["versions"]["B"]["items_period_label_wrong"], 1)

    def test_number_from_another_row_keeps_its_column(self):
        pred, gt, filing = toy_case("roa")
        set_item(pred, "net_income", value_reported=70)  # "Operating income" 2025, cited as "Net income"
        pred["predicted_ratio"] = 70 / 500
        out = self.verify(pred, gt, filing)
        item = next(i for i in out["items"] if i["input"] == "net_income")
        self.assertFalse(item["trail"]["in_cited_row"])
        self.assertEqual(item["trail"]["column_evidence"], "elsewhere")
        self.assertTrue(item["checks"]["period_correct"])
        self.assertFalse(item["checks"]["value_correct"])
        self.assertEqual(out["verification_status"], "mismatch")

    def test_wrong_scale_is_a_unit_error(self):
        pred, gt, filing = toy_case("current_ratio")
        set_item(pred, "current_assets", scale="thousands")
        set_item(pred, "current_liabilities", scale="thousands")
        out = self.verify(pred, gt, filing)  # ratio still 2.0: scale cancels out
        self.assertEqual(out["verdict"], "correct")
        self.assertEqual(out["verification_status"], "correct_but_unsupported")
        for item in out["items"]:
            self.assertFalse(item["checks"]["unit_correct"])
            self.assertFalse(item["checks"]["value_correct"])

    def test_label_not_in_statement_is_ungrounded(self):
        pred, gt, filing = toy_case("current_ratio")
        set_item(pred, "current_assets", source_label="Liquid assets total")
        out = self.verify(pred, gt, filing)
        self.assertEqual(out["verification_status"], "correct_but_unsupported")
        item = next(i for i in out["items"] if i["input"] == "current_assets")
        self.assertTrue(item["item_correct"])  # the number itself is right
        self.assertFalse(item["grounded"])
        self.assertIsNone(item["trail"]["label_match"])
        self.assertTrue(item["trail"]["found_anywhere"])

    def test_number_nowhere_in_filing(self):
        pred, gt, filing = toy_case("gross_profit_margin")
        set_item(pred, "cost_of_revenue", value_reported=612)
        pred["predicted_ratio"] = (1000 - 612) / 1000
        out = self.verify(pred, gt, filing)
        item = next(i for i in out["items"] if i["input"] == "cost_of_revenue")
        self.assertFalse(item["trail"]["found_anywhere"])
        self.assertEqual(item["checks"]["period_basis"], "label")  # nothing in the text to read a column from
        self.assertEqual(out["verification_status"], "mismatch")

    def test_net_income_cited_from_cash_flow_statement_is_fine(self):
        pred, gt, filing = toy_case("roa")
        set_item(pred, "net_income", source_statement="cash_flow_statement")
        out = self.verify(pred, gt, filing)
        self.assertEqual(out["verification_status"], "verified")

    def test_header_years_are_not_numbers(self):
        stmt = {"rows": [["", "2025", "2024"], ["", "2025", "2024"], ["Total", "2,025", "7"]]}
        hits = V.find_number(stmt, 2025)
        self.assertEqual([(h["row"], h["offset"]) for h in hits], [(2, 0)])
        self.assertIsNone(V._cell_number("December 31, 2025"))

    def test_labels(self):
        self.assertEqual(V.label_match("Total shareholders’ equity", "Total shareholders' equity:"), "exact")
        self.assertEqual(V.label_match("Net income", "Net income attributable to parent"), "partial")
        self.assertIsNone(V.label_match("Net income", "Net incomes"))
        self.assertIsNone(V.label_match(None, "Net income"))

    def test_xbrl_items_have_no_text_trail(self):
        pred, gt, filing = toy_case("current_ratio")
        pred["version"] = "D"
        for name, inp in zip(("current_assets", "current_liabilities"), gt["inputs"]):
            set_item(pred, name, value_reported=inp["value"], scale="units", source_statement=None,
                     source_label="xbrl:ToyTag")
        out = self.verify(pred, gt, filing)
        self.assertEqual(out["verification_status"], "verified")
        for item in out["items"]:
            self.assertEqual(item["origin"], "xbrl")
            self.assertIsNone(item["trail"])
            self.assertIsNone(item["checks"]["unit_correct"])

    def test_status_mapping(self):
        pred, gt, filing = toy_case("current_ratio")
        for status, expected in (("missing_input", "abstained"), ("parse_failure", "pipeline_failure"),
                                 ("leak_check_failed", "preprocessing_failure"),
                                 ("undefined_division", "mismatch")):
            p = dict(pred, status=status, predicted_ratio=None)
            self.assertEqual(self.verify(p, gt, filing)["verification_status"], expected, status)
        self.assertEqual(self.verify(pred, None, filing)["verification_status"], "not_evaluable")

    def test_output_is_valid_json(self):
        out = self.verify(*toy_case("roe"))
        json.dumps(out, allow_nan=False)


def row(version, filing, ratio, verdict, pred=1.0, gt=1.0, status=None, company=None):
    status = status or {"correct": "ok", "wrong_value": "ok", "abstained": "missing_input",
                        "pipeline_failure": "parse_failure",
                        "preprocessing_failure": "leak_check_failed"}[verdict]
    return {"version": version, "filing_id": filing, "company": company or filing.split("_")[0],
            "ratio": ratio, "status": status, "predicted_ratio": pred, "ground_truth_status": "available",
            "ground_truth_ratio": gt, "verdict": verdict,
            "verification_status": {"correct": "verified", "wrong_value": "mismatch"}.get(verdict, verdict),
            "relative_error": None if pred is None else abs(pred - gt) / abs(gt),
            "absolute_error": None if pred is None else abs(pred - gt)}


class MetricsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = R.load_rules()

    def test_counts_denominators_and_coverage(self):
        ratios = ["r1", "r2"]
        selected = {"AAA_1": "AAA", "BBB_1": "BBB", "CCC_1": "CCC"}
        gt_status = {(f, r): "available" for f in selected for r in ratios}
        gt_status[("CCC_1", "r2")] = "mapping_unavailable"
        rows = []
        for v in ("A", "C"):
            rows += [row(v, "AAA_1", "r1", "correct"), row(v, "AAA_1", "r2", "correct", pred=1.005),
                     row(v, "CCC_1", "r1", "correct"),
                     row(v, "CCC_1", "r2", "correct")]  # not evaluable: GT missing
        rows += [row("A", "BBB_1", "r1", "wrong_value", pred=1.03), row("A", "BBB_1", "r2", "abstained", pred=None),
                 row("C", "BBB_1", "r1", "correct"), row("C", "BBB_1", "r2", "preprocessing_failure", pred=None)]
        s = summarize(rows, self.rules, selected_filings=selected, gt_status=gt_status,
                      versions=["A", "C"], ratios=ratios)
        # BBB_1 failed preprocessing (in C), so it drops out for BOTH versions.
        self.assertEqual(s["records_evaluable"], 3)
        self.assertEqual(s["filings_evaluated"], 1)
        self.assertAlmostEqual(s["coverage"], 1 / 3)
        self.assertEqual(s["failure_buckets"]["ground_truth_mapping_failure"], 1)
        self.assertEqual(s["failure_buckets"]["preprocessing_failure"], 2)
        for v in ("A", "C"):
            self.assertEqual(s["versions"][v]["n_evaluable"], 3)
            self.assertEqual(s["versions"][v]["correct"], 3)
            self.assertAlmostEqual(s["versions"][v]["end_to_end_accuracy"], 3 / 6)
        self.assertEqual(s["sensitivity"]["0.001"]["A"]["correct"], 2)  # the 0.5% miss
        self.assertEqual(s["sensitivity"]["0.05"]["A"]["correct"], 3)

    def test_answer_rate_and_robustness_exclusion(self):
        ratios = ["r1"]
        selected = {"AAA_1": "AAA", "BBB_1": "BBB"}
        gt_status = {(f, "r1"): "available" for f in selected}
        rows = [row("A", "AAA_1", "r1", "abstained", pred=None), row("A", "BBB_1", "r1", "wrong_value", pred=2.0)]
        s = summarize(rows, self.rules, selected_filings=selected, gt_status=gt_status, versions=["A"], ratios=ratios)
        a = s["versions"]["A"]
        self.assertEqual((a["correct"], a["answered"]), (0, 1))
        self.assertEqual(a["answer_rate"], 0.5)
        self.assertEqual(a["selective_accuracy"], 0.0)
        r = summarize(rows, self.rules, selected_filings=selected, gt_status=gt_status, versions=["A"],
                      ratios=ratios, exclude_companies=["AAA"])
        self.assertEqual(r["records_evaluable"], 1)
        md = render_markdown(s, r, run_id="unit", split="test", repeat=1, oracle_ok=None)
        self.assertIn("| A |", md)

    def test_missing_prediction_counts_as_preprocessing_failure(self):
        selected = {"AAA_1": "AAA"}
        s = summarize([], self.rules, selected_filings=selected, gt_status={("AAA_1", "r1"): "available"},
                      versions=["A"], ratios=["r1"])
        self.assertEqual(s["records_evaluable"], 0)
        self.assertEqual(s["failure_buckets"]["preprocessing_failure"], 1)


class OracleOnRealRunTests(unittest.TestCase):
    def test_d_is_100_percent_on_headline(self):
        from agent.version_d import load_ground_truth
        from eval.run import verify_run
        rules = R.load_rules()
        head = rules.raw["headline"]
        path = ROOT / "results" / head["run_id"] / "predictions.jsonl"
        preds = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
        d = [p for p in preds if p["version"] == "D" and p["split"] == head["split"]
             and p["repeat_idx"] == head["repeat_idx"]]
        rows = verify_run(d, load_ground_truth(), rules)
        self.assertEqual(len(rows), 52)
        self.assertEqual({r["verification_status"] for r in rows}, {"verified"})


if __name__ == "__main__":
    unittest.main()
