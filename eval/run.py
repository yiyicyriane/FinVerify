"""Score one experiment run against ground truth.

  python -m eval.run                          # the headline run named in metric_rules.json
  python -m eval.run --run-id <run_id>

Reads   results/<run_id>/predictions.jsonl, data/ground_truth.json,
        data/cleaned_filings/*.json, manifests/metric_rules.json, manifests/experiment_config.json
Writes  results/<run_id>/eval/verification.jsonl   one evidence trail per test/dev prediction
        results/<run_id>/eval/summary.json         headline + robustness metrics, statistics
                                                   (Wilson, McNemar, cluster bootstrap), error taxonomy,
                                                   controls (toys, negative control, naive
                                                   baseline, run-to-run stability)
        results/<run_id>/eval/summary.md           the same as tables
        results/<run_id>/eval/error_labels.csv     error cases for a person to label; the person's
                                                   columns are kept on every re-run
                                                   (docs/error_annotation.md)

Exit code 1 if the oracle D is not 100% on the headline set (scoring or pipeline bug).
No LLM is called; the run is deterministic.
"""

import argparse
import json
from pathlib import Path

from agent.version_d import load_ground_truth
from eval import rules as R
from eval.controls import naive_baseline, negative_control, stability, toy_check
from eval.error_taxonomy import build_cases, taxonomy_summary, write_sheet
from eval.metrics import evaluable_records, render_markdown, summarize
from eval.stats import compute as compute_stats
from eval.verifier import verify_record

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "manifests" / "experiment_config.json"
CLEANED_DIR = ROOT / "data" / "cleaned_filings"
TOY_EXPECTED = ROOT / "experiments" / "toy_filings" / "expected.json"
SCORED_SPLITS = ("test", "dev")  # toys have no XBRL ground truth; they are checked separately


def _load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _read_jsonl(path: Path) -> list:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def _load_filing(filing_id: str, cache: dict):
    if filing_id not in cache:
        path = CLEANED_DIR / f"{filing_id}.json"
        cache[filing_id] = _load_json(path) if path.exists() else None
    return cache[filing_id]


def verify_run(preds: list, gt: dict, rules: R.Rules) -> list:
    cache = {}
    rows = []
    for p in preds:
        if p["split"] not in SCORED_SPLITS:
            continue
        rows.append(verify_record(p, gt.get((p["filing_id"], p["ratio"])),
                                  _load_filing(p["filing_id"], cache), rules))
    rows.sort(key=lambda r: (r["split"], r["repeat_idx"], r["version"], r["filing_id"], r["ratio"]))
    return rows


def main(argv=None) -> int:
    rules = R.load_rules()
    head = rules.raw["headline"]
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run-id", default=head["run_id"])
    parser.add_argument("--results-dir", default=str(ROOT / "results"))
    parser.add_argument("--quiet", action="store_true", help="do not print the summary")
    args = parser.parse_args(argv)

    run_dir = Path(args.results_dir) / args.run_id
    out_dir = run_dir / "eval"
    config = _load_json(CONFIG_PATH)
    preds = _read_jsonl(run_dir / "predictions.jsonl")
    gt = load_ground_truth()

    rows = verify_run(preds, gt, rules)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "verification.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False, allow_nan=False) + "\n" for r in rows), encoding="utf-8")

    dev = set(config["dev_filings"])
    selected = {f: rec["company"] for (f, _), rec in gt.items() if f not in dev}
    test_filings = {p["filing_id"] for p in preds if p["split"] == head["split"]}
    unexpected = test_filings - set(selected)
    if unexpected:
        raise SystemExit(f"test predictions for filings outside the selection: {sorted(unexpected)}")
    gt_status = {k: rec["ground_truth_status"] for k, rec in gt.items()}
    versions, ratios = head["versions"], config["ratios"]
    headline_rows = [r for r in rows if r["split"] == head["split"] and r["repeat_idx"] == head["repeat_idx"]]
    common = dict(selected_filings=selected, gt_status=gt_status, versions=versions, ratios=ratios)
    main_summary = summarize(headline_rows, rules, **common)
    robust_summary = summarize(headline_rows, rules, exclude_companies=rules.raw["robustness"]["exclude_companies"],
                               **common)

    oracle_ok = None
    if "D" in versions:
        d = main_summary["versions"]["D"]
        oracle_ok = d["n_evaluable"] > 0 and d["correct"] == d["n_evaluable"]

    # Error cases of the headline set -> annotation sheet (a person's labels are kept).
    ev = evaluable_records(headline_rows, **common)
    cases = build_cases([r for v in versions for r in ev["rows"][v]], rules)
    sheet = write_sheet(out_dir / "error_labels.csv", cases)
    taxonomy = taxonomy_summary(sheet, versions)

    controls = {
        "toy_check": toy_check(preds, _load_json(TOY_EXPECTED), rules, versions=versions,
                               repeat=head["repeat_idx"]),
        "negative_control": negative_control(headline_rows, gt, selected, rules, versions=versions),
        "naive_baseline": naive_baseline(gt, selected, rules, ratios=ratios),
        "stability": stability(rows, versions=versions, split=head["split"],
                               repeats=rules.raw["robustness"]["stability_repeats"]),
    }

    statistics = compute_stats(ev["rows"], selected, rules, versions=versions, ratios=ratios)

    summary = {"run_id": args.run_id, "split": head["split"], "repeat_idx": head["repeat_idx"],
               "oracle_ok": oracle_ok, "headline": main_summary, "robustness": robust_summary,
               "statistics": statistics, "error_taxonomy": taxonomy, "controls": controls}
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    md = render_markdown(main_summary, robust_summary, run_id=args.run_id, split=head["split"],
                         repeat=head["repeat_idx"], oracle_ok=oracle_ok, taxonomy=taxonomy, controls=controls,
                         stats=statistics)
    (out_dir / "summary.md").write_text(md, encoding="utf-8")
    if not args.quiet:
        print(md)
        print(f"Wrote {out_dir}/verification.jsonl ({len(rows)} rows), summary.json, summary.md, "
              f"error_labels.csv ({len(cases)} cases)")
    return 0 if oracle_ok in (None, True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
