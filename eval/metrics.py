"""Headline metrics from verification rows (eval/verifier.py), as defined in
manifests/metric_rules.json.

Covered here: conditional and end-to-end accuracy, per-ratio accuracy, coverage,
failure buckets, answer rate, selective accuracy, error sizes, verification-status
counts, the tolerance sensitivity table and, per version, the secondary metrics
from eval/error_taxonomy.py. The same function gives the
robustness row (``exclude_companies``). Confidence intervals and paired tests
are added separately (eval/stats.py, later phase).
"""

import math
import statistics
from collections import Counter
from typing import Dict, Iterable, List, Optional, Tuple

from eval import rules as R
from eval.error_taxonomy import LABELS, secondary_metrics


def _rate(k: int, n: int) -> Optional[float]:
    return k / n if n else None


def _finite(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def evaluable_records(rows: Iterable[dict], *, selected_filings: Dict[str, str],
                      gt_status: Dict[Tuple[str, str], str], versions: List[str], ratios: List[str],
                      exclude_companies: Iterable[str] = ()) -> dict:
    """Which (filing, ratio) records every version is scored on, and why others are not.

    Filing-level preprocessing failure: any version hit leak_check_failed, or a
    version produced no prediction at all for the filing. Same for every version.
    """
    excluded = set(exclude_companies)
    selected = {f: c for f, c in selected_filings.items() if c not in excluded}
    rows = [r for r in rows if r["filing_id"] in selected and r["version"] in versions]
    by_key = {(r["version"], r["filing_id"], r["ratio"]): r for r in rows}
    pre_failed = {r["filing_id"] for r in rows if r["verdict"] == "preprocessing_failure"}
    for f in selected:
        for v in versions:
            if any((v, f, ratio) not in by_key for ratio in ratios):
                pre_failed.add(f)
    gt_missing = {(f, ratio) for f in selected for ratio in ratios
                  if gt_status.get((f, ratio)) != R.GT_EVALUABLE_STATUS}
    evaluable = [(f, ratio) for f in sorted(selected) for ratio in ratios
                 if f not in pre_failed and (f, ratio) not in gt_missing]
    return {"excluded": excluded, "selected": selected, "by_key": by_key, "pre_failed": pre_failed,
            "gt_missing": gt_missing, "evaluable": evaluable,
            "rows": {v: [by_key[(v, f, ratio)] for f, ratio in evaluable] for v in versions}}


def summarize(rows: Iterable[dict], rules: R.Rules, *, selected_filings: Dict[str, str],
              gt_status: Dict[Tuple[str, str], str], versions: List[str], ratios: List[str],
              exclude_companies: Iterable[str] = ()) -> dict:
    """Metrics for one record set.

    rows              verification rows of one split and repeat
    selected_filings  {filing_id: company} that should have been scored
    gt_status         {(filing_id, ratio): ground_truth_status} from data/ground_truth.json
    """
    e = evaluable_records(rows, selected_filings=selected_filings, gt_status=gt_status,
                          versions=versions, ratios=ratios, exclude_companies=exclude_companies)
    excluded, selected, by_key = e["excluded"], e["selected"], e["by_key"]
    pre_failed, gt_missing, evaluable = e["pre_failed"], e["gt_missing"], e["evaluable"]
    evaluated_filings = {f for f in selected
                         if f not in pre_failed and all((f, r) not in gt_missing for r in ratios)}
    n_selected_records = len(selected) * len(ratios)

    out = {
        "rules_version": rules.version,
        "excluded_companies": sorted(excluded),
        "filings_selected": len(selected),
        "filings_evaluated": len(evaluated_filings),
        "coverage": _rate(len(evaluated_filings), len(selected)),
        "records_selected": n_selected_records,
        "records_evaluable": len(evaluable),
        "failure_buckets": {
            "ground_truth_mapping_failure": len(gt_missing),
            "preprocessing_failure": sum(1 for f in pre_failed for _ in ratios),
            "agent_failure": {},
        },
        "versions": {},
        "sensitivity": {},
    }

    for v in versions:
        ev_rows = [by_key[(v, f, ratio)] for f, ratio in evaluable]
        correct = [r for r in ev_rows if r["verdict"] == "correct"]
        answered = [r for r in ev_rows if r["status"] in rules.status_category
                    and rules.status_category[r["status"]] == "scored_by_value"
                    and _finite(r["predicted_ratio"])]
        rel = [r["relative_error"] for r in answered if r["relative_error"] is not None]
        abs_ = [r["absolute_error"] for r in answered if r["absolute_error"] is not None]
        per_ratio = {}
        for ratio in ratios:
            rr = [r for r in ev_rows if r["ratio"] == ratio]
            k = sum(1 for r in rr if r["verdict"] == "correct")
            per_ratio[ratio] = {"correct": k, "n": len(rr), "accuracy": _rate(k, len(rr))}
        out["versions"][v] = {
            "correct": len(correct),
            "n_evaluable": len(ev_rows),
            "conditional_accuracy": _rate(len(correct), len(ev_rows)),
            "end_to_end_accuracy": _rate(len(correct), n_selected_records),
            "answered": len(answered),
            "answer_rate": _rate(len(answered), len(ev_rows)),
            "selective_accuracy": _rate(len(correct), len(answered)),
            "verdicts": dict(Counter(r["verdict"] for r in ev_rows)),
            "verification_status": dict(Counter(r["verification_status"] for r in ev_rows)),
            "median_relative_error": statistics.median(rel) if rel else None,
            "max_relative_error": max(rel) if rel else None,
            "median_absolute_error": statistics.median(abs_) if abs_ else None,
            "items_period_label_wrong": sum(
                1 for r in ev_rows for i in r.get("items") or []
                if (i.get("checks") or {}).get("period_label_correct") is False),
            "per_ratio": per_ratio,
            "secondary": secondary_metrics(ev_rows, rules),
        }
        out["failure_buckets"]["agent_failure"][v] = len(ev_rows) - len(correct)

    for tol in rules.sensitivity:
        row = {}
        for v in versions:
            ev_rows = [by_key[(v, f, ratio)] for f, ratio in evaluable]
            k = sum(1 for r in ev_rows
                    if R.verdict(r["status"], r["predicted_ratio"], r["ground_truth_status"],
                                 r["ground_truth_ratio"], rules, relative=tol) == "correct")
            row[v] = {"correct": k, "n": len(ev_rows), "accuracy": _rate(k, len(ev_rows))}
        out["sensitivity"][str(tol)] = row
    return out


# --- markdown ---------------------------------------------------------------------------

def _pct(x) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def _kn(k, n) -> str:
    return f"{_pct(_rate(k, n))} ({k}/{n})"


def _err(x) -> str:
    return "n/a" if x is None else f"{100 * x:.3f}%"


def _secondary_lines(main: dict, versions: List[str]) -> List[str]:
    lines = ["", "## Secondary metrics: inputs and formula", "",
             "| Version | Extraction (value+period+unit) | Value | Period (year column) | Unit "
             "| Period date label | Number in cited row | Formula | Arithmetic | Not in cited statement "
             "| Deviation from own inputs (median / max / >0.1%) |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for v in versions:
        s = main["versions"][v]["secondary"]
        nic = "n/a" if s["hallucinated_numbers"] is None else str(s["hallucinated_numbers"])
        dev = (f"{_err(s['own_input_deviation_median'])} / {_err(s['own_input_deviation_max'])} / "
               f"{s['own_input_deviation_over_0.1pct']} ({s['own_input_deviation_over_0.1pct_beyond_rounding']} "
               "beyond rounding)")
        lines.append(
            f"| {v} | {_pct(s['extraction_accuracy'])} | {_pct(s['value_accuracy'])} "
            f"| {_pct(s['period_selection_accuracy'])} | {_pct(s['unit_accuracy'])} "
            f"| {_pct(s['period_label_accuracy'])} | {_pct(s['grounding_rate'])} "
            f"| {_pct(s['formula_accuracy'])} | {_pct(s['arithmetic_accuracy'])} | {nic} | {dev} |")
    items = main["versions"][versions[0]]["secondary"]["items_required"] if versions else 0
    lines += ["", f"Rates over the {items} required inputs per version (formula and arithmetic: over records "
              "with a value). B, C and C_tool share one extraction per record, so their input columns match "
              "by design. D reads XBRL, so unit and cited-row checks do not apply (n/a). "
              "Deviation from own inputs: the answer vs the version's own inputs put through the defined "
              "formula, over answers consistent within 1%; it isolates arithmetic precision. \"Beyond "
              "rounding\": the gap is larger than rounding to the decimals the answer was given with."]
    return lines


def _taxonomy_lines(taxonomy: dict, versions: List[str]) -> List[str]:
    lines = []
    titles = {"agent_failure": "Error taxonomy: agent failures (final ratio wrong)",
              "hidden_error": "Hidden errors: ratio within tolerance, but an input is wrong or unsupported"}
    for group, title in titles.items():
        per_v = taxonomy.get(group, {})
        if not any(per_v.get(v, {}).get("cases") for v in versions):
            continue
        lines += ["", f"## {title}", "",
                  "| Version | Cases | Confirmed by a person | " + " | ".join(LABELS) + " |",
                  "|---|---|---|" + "---|" * len(LABELS)]
        for v in versions:
            s = per_v.get(v, {"cases": 0, "confirmed": 0, "labels": {}})
            lines.append(f"| {v} | {s['cases']} | {s['confirmed']}/{s['cases']} | "
                         + " | ".join(str(s["labels"].get(l, 0) or "") for l in LABELS) + " |")
    if lines:
        lines += ["", "Multi-label counts. Until a person confirms a case (error_labels.csv, "
                  "docs/error_annotation.md), its automatic labels are counted."]
    return lines


def _controls_lines(controls: dict, main: dict, versions: List[str], ratios: List[str]) -> List[str]:
    lines = ["", "## Controls"]
    toys = controls.get("toy_check")
    if toys:
        lines += ["", "### Known-answer toy filings (value only, repeat 1)", "",
                  "| Version | Correct | Status as expected | Misses |", "|---|---|---|---|"]
        for v in versions:
            t = toys[v]
            misses = "; ".join(f"{m['filing_id'].split('_')[0]} {m['ratio']}: got {m['predicted']} "
                               f"({m['status']}), expected {m['expected']}" for m in t["misses"]) or "none"
            lines.append(f"| {v} | {_kn(t['correct'], t['n'])} | {t['status_matches']}/{t['n']} | {misses} |")
    neg = controls.get("negative_control")
    if neg:
        lines += ["", "### Negative control: predictions scored against other companies' ground truth", "",
                  "| Version | Pairs | Judged correct | False-positive rate |", "|---|---|---|---|"]
        for v in versions:
            n = neg[v]
            lines.append(f"| {v} | {n['pairs']} | {n['judged_correct']} | {_pct(n['false_positive_rate'])} |")
        lines += ["", "Expected near 0: a scorer that is right by coincidence would show up here."]
        d_examples = neg.get("D", {}).get("examples") or []
        if d_examples:
            lines.append("D uses the true inputs, so its hits are pairs of different companies whose true "
                         "ratios lie within 1% of each other (" + "; ".join(d_examples) + "). That is the "
                         "chance-collision floor of the tolerance, not a scoring bug.")
    base = controls.get("naive_baseline")
    if base:
        lines += ["", "### Naive baseline: leave-one-company-out median", "",
                  "| | Accuracy | " + " | ".join(ratios) + " | Median rel. error |",
                  "|---|---|" + "---|" * len(ratios) + "---|",
                  f"| Baseline | {_kn(base['correct'], base['n'])} | "
                  + " | ".join(_kn(base["per_ratio"][r]["correct"], base["per_ratio"][r]["n"]) for r in ratios)
                  + f" | {_err(base['median_relative_error'])} |"]
        for v in versions:
            s = main["versions"][v]
            lines.append(f"| {v} | {_kn(s['correct'], s['n_evaluable'])} | "
                         + " | ".join(_kn(s["per_ratio"][r]["correct"], s["per_ratio"][r]["n"]) for r in ratios)
                         + f" | {_err(s['median_relative_error'])} |")
        lines += ["", "Stand-in for the plan's industry median: the 7 companies are in 7 different "
                  "industries (docs/metric_rules.md)."]
    stab = controls.get("stability")
    if stab:
        reps = list(next(iter(stab.values()))["accuracy_by_repeat"]) if stab else []
        lines += ["", f"### Run-to-run stability (repeats {', '.join(reps)})", "",
                  "| Version | Same value in every repeat | Same verdict | "
                  + " | ".join(f"Accuracy r{i}" for i in reps) + " |",
                  "|---|---|---|" + "---|" * len(reps)]
        for v in versions:
            s = stab[v]
            lines.append(f"| {v} | {s['same_value']}/{s['records']} | {s['same_verdict']}/{s['records']} | "
                         + " | ".join(_kn(s["accuracy_by_repeat"][i]["correct"], s["accuracy_by_repeat"][i]["n"])
                                      for i in reps) + " |")
    return lines


def _ci(pair) -> str:
    lo, hi = pair
    return "n/a" if lo is None else f"[{100 * lo:.1f}%, {100 * hi:.1f}%]"


def _pp(x) -> str:
    return "n/a" if x is None else f"{100 * x:+.1f} pp"


def _pp_ci(pair) -> str:
    lo, hi = pair
    return f"[{100 * lo:+.1f}, {100 * hi:+.1f}] pp"


def _comparison_rows(comparisons: dict) -> List[str]:
    rows = ["| Comparison | X correct | Y correct | Difference X - Y | Company bootstrap 95% CI "
            "| Only X correct | Only Y correct | Exact McNemar p |",
            "|---|---|---|---|---|---|---|---|"]
    for name, c in comparisons.items():
        rows.append(f"| {name} | {c['x_correct']}/{c['n']} | {c['y_correct']}/{c['n']} | {_pp(c['difference'])} "
                    f"| {_pp_ci(c['cluster_bootstrap'])} | {c['only_x_correct']} | {c['only_y_correct']} "
                    f"| {c['mcnemar_p']:.3g} |")
    return rows


def _stats_lines(stats: dict, versions: List[str]) -> List[str]:
    b = stats["bootstrap"]
    lines = ["", "## Uncertainty and paired comparisons", "",
             "| Version | Accuracy | Wilson 95% CI | Company bootstrap 95% CI |", "|---|---|---|---|"]
    for v in versions:
        s = stats["versions"][v]
        lines.append(f"| {v} | {_kn(s['correct'], s['n'])} | {_ci(s['wilson'])} | {_ci(s['cluster_bootstrap'])} |")
    lines += ["", "Pre-specified comparisons (1% tolerance, same records):", ""]
    lines += _comparison_rows(stats["comparisons"])
    exp = stats["exploratory"]
    lines += ["", f"EXPLORATORY, not pre-specified: the same comparisons at {100 * exp['tolerance']:g}% "
              "tolerance (from the sensitivity table), where LLM arithmetic imprecision shows:", ""]
    lines += _comparison_rows(exp["comparisons"])
    lines += ["", f"Company bootstrap: {b['clusters']} companies resampled with replacement, {b['draws']:,} draws, "
              f"seed {b['seed']}; with so few clusters the intervals are rough. Records within a filing and "
              "filings within a company are not independent, while the exact McNemar test assumes independent "
              "pairs. Repeats are identical (temperature 0, fixed seed), so they add no sampling information."]
    return lines


def render_markdown(main: dict, robust: dict, *, run_id: str, split: str, repeat: int,
                    oracle_ok: Optional[bool], taxonomy: Optional[dict] = None,
                    controls: Optional[dict] = None, stats: Optional[dict] = None) -> str:
    versions = list(main["versions"])
    ratios = list(next(iter(main["versions"].values()))["per_ratio"]) if versions else []
    lines = [
        f"# Evaluation summary: {run_id}",
        "",
        f"Split `{split}`, repeat {repeat}. Metric rules {main['rules_version']} "
        "(manifests/metric_rules.json, docs/metric_rules.md). Generated by `python -m eval.run`.",
        "",
        "## Headline: final ratio accuracy (1% relative tolerance)",
        "",
        "| Version | Conditional accuracy | End-to-end | Answer rate | Selective accuracy "
        "| Verified | Correct but unsupported | Median rel. error | Max rel. error |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for v in versions:
        s = main["versions"][v]
        vs = s["verification_status"]
        lines.append(
            f"| {v} | {_kn(s['correct'], s['n_evaluable'])} | {_pct(s['end_to_end_accuracy'])} "
            f"| {_pct(s['answer_rate'])} | {_pct(s['selective_accuracy'])} "
            f"| {vs.get('verified', 0)} | {vs.get('correct_but_unsupported', 0)} "
            f"| {_err(s['median_relative_error'])} | {_err(s['max_relative_error'])} |")
    lines += ["", "## Accuracy per ratio", "",
              "| Version | " + " | ".join(ratios) + " |",
              "|---|" + "---|" * len(ratios)]
    for v in versions:
        pr = main["versions"][v]["per_ratio"]
        lines.append(f"| {v} | " + " | ".join(_kn(pr[r]["correct"], pr[r]["n"]) for r in ratios) + " |")

    if stats:
        lines += _stats_lines(stats, versions)
    lines += _secondary_lines(main, versions)
    if taxonomy:
        lines += _taxonomy_lines(taxonomy, versions)

    fb = main["failure_buckets"]
    lines += ["", "## Coverage and failure buckets", "",
              f"- Coverage: {main['filings_evaluated']}/{main['filings_selected']} filings "
              f"({_pct(main['coverage'])}); {main['records_evaluable']}/{main['records_selected']} records evaluable",
              f"- Ground-truth mapping failures: {fb['ground_truth_mapping_failure']} records",
              f"- Preprocessing failures: {fb['preprocessing_failure']} records",
              "- Agent failures (evaluable but not correct): "
              + ", ".join(f"{v} {n}" for v, n in fb["agent_failure"].items()),
              "", "Verdicts on evaluable records:", ""]
    for v in versions:
        verdicts = ", ".join(f"{k} {n}" for k, n in sorted(main["versions"][v]["verdicts"].items()))
        lines.append(f"- {v}: {verdicts}")
    lines += ["", "Inputs whose claimed period date is off by more than 7 days although the number "
              "may be right (metadata check, not counted as an error since rules v1.1): "
              + ", ".join(f"{v} {main['versions'][v]['items_period_label_wrong']}" for v in versions)]

    lines += ["", f"## Robustness: without {', '.join(robust['excluded_companies'])}", "",
              "| Version | Conditional accuracy |", "|---|---|"]
    for v in versions:
        s = robust["versions"][v]
        lines.append(f"| {v} | {_kn(s['correct'], s['n_evaluable'])} |")

    tols = list(main["sensitivity"])
    lines += ["", "## Sensitivity to the tolerance (relative)", "",
              "| Version | " + " | ".join(f"{100 * float(t):g}%" for t in tols) + " |",
              "|---|" + "---|" * len(tols)]
    for v in versions:
        lines.append(f"| {v} | " + " | ".join(
            _kn(main["sensitivity"][t][v]["correct"], main["sensitivity"][t][v]["n"]) for t in tols) + " |")

    if controls:
        lines += _controls_lines(controls, main, versions, ratios)
    if oracle_ok is not None:
        lines += ["", "## Oracle check", "",
                  "- D (XBRL inputs + Python calculator): "
                  + ("100% as required." if oracle_ok else "NOT 100%: scoring or pipeline bug, results not usable.")]
    lines += ["", "Verified = ratio correct and every input correct and found in the cited row. "
              "Correct but unsupported = ratio correct but some input wrong or not where the model cited it.",
              "" if stats else "No confidence intervals or significance tests in this rendering.", ""]
    return "\n".join(lines)
