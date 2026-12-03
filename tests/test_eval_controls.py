"""Offline tests for eval/controls.py on hand-made data, plus one real-data check:
the oracle D must get every toy filing right."""

import json
import unittest

from eval import controls as K
from eval import rules as R
from tests.helpers import ROOT, TOY_DIR, load_json


def gt_rec(filing, ratio, value, status="available"):
    return {"filing_id": filing, "ratio": ratio, "company": filing.split("_")[0],
            "ground_truth_status": status, "ground_truth_ratio": value}


def vrow(version, filing, ratio, pred, verdict="correct", repeat=1, status="ok"):
    return {"version": version, "filing_id": filing, "ratio": ratio, "predicted_ratio": pred,
            "status": status, "verdict": verdict, "repeat_idx": repeat, "split": "test"}


class ControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = R.load_rules()

    def test_toy_check(self):
        expected = {"T": {"r": {"expected_ratio": 2.0, "expected_status": "ok"},
                          "z": {"expected_ratio": None, "expected_status": "undefined_division"}}}
        preds = [dict(vrow("A", "T", "r", 2.01), split="toy"),
                 dict(vrow("A", "T", "z", 0.0), split="toy"),           # invented a number
                 dict(vrow("C", "T", "r", 2.0), split="toy"),
                 dict(vrow("C", "T", "z", None, status="undefined_division"), split="toy"),
                 dict(vrow("C", "T", "r", 9.9, repeat=2), split="toy")]  # other repeat: ignored
        out = K.toy_check(preds, expected, self.rules, versions=["A", "C"], repeat=1)
        self.assertEqual((out["A"]["correct"], out["A"]["n"]), (1, 2))
        self.assertEqual(out["A"]["misses"][0]["ratio"], "z")
        self.assertEqual((out["C"]["correct"], out["C"]["status_matches"]), (2, 2))

    def test_negative_control_counts_coincidences(self):
        selected = {"AAA_1": "AAA", "BBB_1": "BBB", "CCC_1": "CCC"}
        gt = {("AAA_1", "r"): gt_rec("AAA_1", "r", 1.0), ("BBB_1", "r"): gt_rec("BBB_1", "r", 2.0),
              ("CCC_1", "r"): gt_rec("CCC_1", "r", 1.005)}
        rows = [vrow("A", f, "r", g["ground_truth_ratio"]) for (f, _), g in gt.items()]  # all perfect
        out = K.negative_control(rows, gt, selected, self.rules, versions=["A"])["A"]
        self.assertEqual(out["pairs"], 6)
        self.assertEqual(out["judged_correct"], 2)  # AAA vs CCC and CCC vs AAA are within 1%
        self.assertAlmostEqual(out["false_positive_rate"], 2 / 6)

    def test_negative_control_skips_same_company_and_missing_truth(self):
        selected = {"AAA_1": "AAA", "AAA_2": "AAA", "BBB_1": "BBB"}
        gt = {("AAA_1", "r"): gt_rec("AAA_1", "r", 1.0), ("AAA_2", "r"): gt_rec("AAA_2", "r", 1.0),
              ("BBB_1", "r"): gt_rec("BBB_1", "r", None, status="mapping_unavailable")}
        out = K.negative_control([vrow("A", "AAA_1", "r", 1.0)], gt, selected, self.rules, versions=["A"])
        self.assertEqual(out["A"]["pairs"], 0)

    def test_naive_baseline_leaves_the_company_out(self):
        selected = {"AAA_1": "AAA", "AAA_2": "AAA", "BBB_1": "BBB", "CCC_1": "CCC"}
        gt = {("AAA_1", "r"): gt_rec("AAA_1", "r", 1.0), ("AAA_2", "r"): gt_rec("AAA_2", "r", 1.0),
              ("BBB_1", "r"): gt_rec("BBB_1", "r", 2.0), ("CCC_1", "r"): gt_rec("CCC_1", "r", 3.0)}
        out = K.naive_baseline(gt, selected, self.rules, ratios=["r"])
        # AAA: median(2, 3) = 2.5 wrong; BBB: median(1, 1, 3) = 1 wrong; CCC: median(1, 1, 2) = 1 wrong
        self.assertEqual((out["correct"], out["n"]), (0, 4))
        gt[("CCC_1", "r")] = gt_rec("CCC_1", "r", 1.0)
        out = K.naive_baseline(gt, selected, self.rules, ratios=["r"])
        # AAA: median(2, 1) = 1.5 wrong (x2); BBB: median(1, 1, 1) = 1 wrong; CCC: median(1, 1, 2) = 1 right
        self.assertEqual(out["per_ratio"]["r"]["correct"], 1)

    def test_stability(self):
        rows = [vrow("A", "F", "r", 0.5, repeat=i) for i in (1, 2, 3)]
        rows += [vrow("A", "G", "r", 0.5, repeat=1), vrow("A", "G", "r", 0.51, repeat=2),
                 vrow("A", "G", "r", 0.7, "wrong_value", repeat=3)]
        rows.append(vrow("A", "H", "r", 0.5, repeat=1))  # missing repeats: not compared
        out = K.stability(rows, versions=["A"], repeats=[1, 2, 3], split="test")["A"]
        self.assertEqual((out["records"], out["same_value"], out["same_verdict"]), (2, 1, 1))
        self.assertEqual(out["accuracy_by_repeat"]["3"], {"correct": 1, "n": 2})


class OracleToyTests(unittest.TestCase):
    def test_d_gets_every_toy_right(self):
        rules = R.load_rules()
        head = rules.raw["headline"]
        path = ROOT / "results" / head["run_id"] / "predictions.jsonl"
        preds = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
        out = K.toy_check(preds, load_json(TOY_DIR / "expected.json"), rules, versions=["D"],
                          repeat=head["repeat_idx"])["D"]
        self.assertEqual((out["correct"], out["n"], out["status_matches"]), (24, 24, 24))


if __name__ == "__main__":
    unittest.main()
