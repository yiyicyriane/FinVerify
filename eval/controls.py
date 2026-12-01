"""Validation controls (manifests/metric_rules.json: toy_check, negative_control,
naive_baseline; plus run-to-run stability over the repeats).

  toy_check          known-answer toy filings: every version vs the hand-computed answers.
                     If a version fails here, suspect the code, not the model.
  negative_control   score each prediction against OTHER companies' ground truth for the
                     same ratio. The share judged "correct" is the false-positive rate of
                     the scoring itself; it should be near 0.
  naive_baseline     predict the median of the same ratio over the other companies'
                     filings (leave one company out). The LLM versions must beat it.
  stability          do repeats 1-3 give the same values and verdicts?

The oracle D (must be 100%) is reported by eval/run.py from the headline summary.
"""

import math
import statistics
from collections import Counter, defaultdict
from typing import Dict, List, Tuple

from eval import rules as R


def _rate(k, n):
    return k / n if n else None


# --- known-answer toys ---------------------------------------------------------------------

def toy_check(preds: List[dict], expected: dict, rules: R.Rules, *, versions: List[str],
              repeat: int) -> dict:
    """preds: prediction rows of split "toy"; expected: experiments/toy_filings/expected.json."""
    out = {}
    for v in versions:
        rows = [p for p in preds if p["split"] == "toy" and p["version"] == v and p["repeat_idx"] == repeat]
        correct = status_ok = 0
        misses = []
        for p in sorted(rows, key=lambda p: (p["filing_id"], p["ratio"])):
            exp = expected[p["filing_id"]][p["ratio"]]
            hit = R.toy_correct(p["predicted_ratio"], exp["expected_ratio"], rules)
            correct += hit
            status_ok += p["status"] == exp["expected_status"]
            if not hit:
                misses.append({"filing_id": p["filing_id"], "ratio": p["ratio"], "predicted": p["predicted_ratio"],
                               "status": p["status"], "expected": exp["expected_ratio"],
                               "expected_status": exp["expected_status"]})
        out[v] = {"n": len(rows), "correct": correct, "accuracy": _rate(correct, len(rows)),
                  "status_matches": status_ok, "misses": misses}
    return out


# --- negative control ----------------------------------------------------------------------

def negative_control(rows: List[dict], gt: Dict[Tuple[str, str], dict], selected: Dict[str, str],
                     rules: R.Rules, *, versions: List[str]) -> dict:
    """rows: headline verification rows. Pairs each prediction with every other company's
    ground truth for the same ratio (all cross-company pairs, so no random pairing)."""
    out = {}
    for v in versions:
        pairs = hits = 0
        examples = []
        for r in rows:
            if r["version"] != v:
                continue
            for f2, company2 in selected.items():
                if company2 == selected.get(r["filing_id"]):
                    continue
                g = gt.get((f2, r["ratio"]))
                if not g or g["ground_truth_status"] != R.GT_EVALUABLE_STATUS:
                    continue
                pairs += 1
                if R.verdict(r["status"], r["predicted_ratio"], g["ground_truth_status"],
                             g["ground_truth_ratio"], rules) == "correct":
                    hits += 1
                    examples.append(f"{r['filing_id']} {r['ratio']} vs {f2}")
        out[v] = {"pairs": pairs, "judged_correct": hits, "false_positive_rate": _rate(hits, pairs),
                  "examples": examples}
    return out


# --- naive baseline ------------------------------------------------------------------------

def naive_baseline(gt: Dict[Tuple[str, str], dict], selected: Dict[str, str], rules: R.Rules, *,
                   ratios: List[str]) -> dict:
    """Leave-one-company-out median of the same ratio, scored like any version."""
    available = {(f, r): g for (f, r), g in gt.items()
                 if f in selected and g["ground_truth_status"] == R.GT_EVALUABLE_STATUS}
    per_ratio = {r: [0, 0] for r in ratios}
    rel = []
    for (f, r), g in sorted(available.items()):
        others = [o["ground_truth_ratio"] for (f2, r2), o in available.items()
                  if r2 == r and selected[f2] != selected[f]]
        if not others:
            continue
        pred = statistics.median(others)
        per_ratio[r][1] += 1
        per_ratio[r][0] += R.within_tolerance(pred, g["ground_truth_ratio"], rules)
        rel.append(R.relative_error(pred, g["ground_truth_ratio"]))
    k = sum(c for c, _ in per_ratio.values())
    n = sum(m for _, m in per_ratio.values())
    finite = [x for x in rel if math.isfinite(x)]
    return {"correct": k, "n": n, "accuracy": _rate(k, n),
            "per_ratio": {r: {"correct": c, "n": m, "accuracy": _rate(c, m)} for r, (c, m) in per_ratio.items()},
            "median_relative_error": statistics.median(finite) if finite else None}


# --- run-to-run stability --------------------------------------------------------------------

def stability(rows: List[dict], *, versions: List[str], repeats: List[int], split: str) -> dict:
    """rows: verification rows of every repeat. Compares the repeats record by record."""
    by_key = defaultdict(dict)
    for r in rows:
        if r["split"] == split and r["repeat_idx"] in repeats:
            by_key[(r["version"], r["filing_id"], r["ratio"])][r["repeat_idx"]] = r
    out = {}
    for v in versions:
        keys = [k for k in by_key if k[0] == v and set(by_key[k]) == set(repeats)]
        same_value = sum(1 for k in keys if len({by_key[k][i]["predicted_ratio"] for i in repeats}) == 1)
        same_verdict = sum(1 for k in keys if len({by_key[k][i]["verdict"] for i in repeats}) == 1)
        acc = {}
        for i in repeats:
            verdicts = Counter(by_key[k][i]["verdict"] for k in keys)
            acc[str(i)] = {"correct": verdicts["correct"], "n": len(keys)}
        out[v] = {"records": len(keys), "same_value": same_value, "same_verdict": same_verdict,
                  "accuracy_by_repeat": acc}
    return out
