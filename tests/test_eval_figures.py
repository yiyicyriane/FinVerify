"""Smoke test for eval/figures.py. Skipped when matplotlib is not installed (it is an
optional dependency, only needed for the figures). Runs the whole evaluation in a
temporary results folder so the repository is not touched."""

import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path

from eval import rules as R
from tests.helpers import ROOT


@unittest.skipUnless(importlib.util.find_spec("matplotlib"), "matplotlib not installed")
class FigureSmokeTests(unittest.TestCase):
    def test_all_figures_are_written(self):
        from eval.figures import make_all
        run_id = R.load_rules().raw["headline"]["run_id"]
        src = ROOT / "results" / run_id
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / run_id
            (run_dir / "eval").mkdir(parents=True)
            shutil.copy(src / "predictions.jsonl", run_dir / "predictions.jsonl")
            shutil.copy(src / "eval" / "error_labels.csv", run_dir / "eval" / "error_labels.csv")
            paths = make_all(run_dir)
            self.assertEqual([p.name for p in paths], ["fig1_accuracy.png", "fig2_tolerance.png",
                                                       "fig3_errors.png", "fig4_arithmetic.png"])
            for p in paths:
                self.assertGreater(p.stat().st_size, 10_000, p.name)
                self.assertEqual(p.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")


if __name__ == "__main__":
    unittest.main()
