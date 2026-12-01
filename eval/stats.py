"""Uncertainty and paired comparisons (manifests/metric_rules.json -> statistics).
Standard library only.

  wilson(k, n)             95% Wilson score interval for one accuracy
  mcnemar_exact(b, c)      two-sided exact McNemar p-value from the discordant counts
  paired(x_rows, y_rows)   accuracy difference X - Y on the same records + McNemar
  cluster_bootstrap(...)   resample companies with replacement (10,000 draws, seed 7380);
                           percentile 95% CI of every accuracy and every difference
  compute(...)             all of the above for the headline set

Pre-specified comparisons: A vs C, B vs C, A vs B at the locked 1% tolerance. The same
comparisons at the 0.1% tolerance are added as EXPLORATORY: they were not planned as
tests and are labelled that way everywhere they appear.

Caveats (also printed in summary.md): records of one filing, and filings of one company,
are not independent; the exact McNemar test assumes independent pairs; with only 7
companies the cluster bootstrap is rough. Repeats are identical (temperature 0, fixed
seed), so they carry no sampling information and are not used here.
"""

import math
import random
from statistics import NormalDist
from typing import Dict, List, Optional, Tuple

from eval import rules as R

Z95 = NormalDist().inv_cdf(0.975)
PAIRS = [("A", "C"), ("B", "C"), ("A", "B")]
BOOTSTRAP_DRAWS = 10_000
BOOTSTRAP_SEED = 7380
EXPLORATORY_TOLERANCE = 0.001


def wilson(k: int, n: int, z: float = Z95) -> Tuple[Optional[float], Optional[float]]:
    if n == 0:
        return None, None
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, center - half), min(1.0, center + half)


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact test: under H0 the b + c discordant pairs split 50/50."""
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def _correct(row: dict, rules: R.Rules, tolerance: Optional[float]) -> bool:
    if tolerance is None:
        return row["verdict"] == "correct"
    return R.verdict(row["status"], row["predicted_ratio"], row["ground_truth_status"],
                     row["ground_truth_ratio"], rules, relative=tolerance) == "correct"


def paired(x_rows: List[dict], y_rows: List[dict], rules: R.Rules, tolerance: Optional[float] = None) -> dict:
    x = {(r["filing_id"], r["ratio"]): _correct(r, rules, tolerance) for r in x_rows}
    y = {(r["filing_id"], r["ratio"]): _correct(r, rules, tolerance) for r in y_rows}
    if set(x) != set(y):
        raise ValueError("paired comparison needs the same records for both versions")
    n = len(x)
    b = sum(1 for k in x if x[k] and not y[k])   # only X correct
    c = sum(1 for k in x if y[k] and not x[k])   # only Y correct
    kx, ky = sum(x.values()), sum(y.values())
    return {"n": n, "x_correct": kx, "y_correct": ky,
            "difference": (kx - ky) / n if n else None,
            "only_x_correct": b, "only_y_correct": c, "mcnemar_p": mcnemar_exact(b, c)}


def _quantile(sorted_values: List[float], q: float) -> float:
    """Linear interpolation between order statistics."""
    pos = q * (len(sorted_values) - 1)
    lo, hi = math.floor(pos), math.ceil(pos)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def cluster_bootstrap(rows_by_version: Dict[str, List[dict]], company_of: Dict[str, str], rules: R.Rules, *,
                      versions: List[str], pairs: List[Tuple[str, str]], tolerance: Optional[float] = None,
                      draws: int = BOOTSTRAP_DRAWS, seed: int = BOOTSTRAP_SEED) -> dict:
    """Percentile 95% CIs from resampling companies (all records of a drawn company go in)."""
    companies = sorted({company_of[r["filing_id"]] for v in versions for r in rows_by_version[v]})
    per = {v: {c: [0, 0] for c in companies} for v in versions}
    for v in versions:
        for r in rows_by_version[v]:
            cell = per[v][company_of[r["filing_id"]]]
            cell[0] += _correct(r, rules, tolerance)
            cell[1] += 1
    rng = random.Random(seed)
    acc = {v: [] for v in versions}
    diff = {f"{x}-{y}": [] for x, y in pairs}
    for _ in range(draws):
        sample = [rng.choice(companies) for _ in companies]
        a = {}
        for v in versions:
            k = sum(per[v][c][0] for c in sample)
            n = sum(per[v][c][1] for c in sample)
            a[v] = k / n
            acc[v].append(a[v])
        for x, y in pairs:
            diff[f"{x}-{y}"].append(a[x] - a[y])
    ci = lambda vals: (_quantile(sorted(vals), 0.025), _quantile(sorted(vals), 0.975))
    return {"clusters": len(companies), "draws": draws, "seed": seed,
            "accuracy": {v: ci(acc[v]) for v in versions},
            "difference": {k: ci(vals) for k, vals in diff.items()}}


def compute(rows_by_version: Dict[str, List[dict]], company_of: Dict[str, str], rules: R.Rules, *,
            versions: List[str], ratios: List[str]) -> dict:
    """rows_by_version: each version's evaluable headline rows (same records for all versions)."""
    pairs = [(x, y) for x, y in PAIRS if x in versions and y in versions]
    out = {"confidence": 0.95, "versions": {}, "comparisons": {}, "exploratory": {}}
    boot = cluster_bootstrap(rows_by_version, company_of, rules, versions=versions, pairs=pairs)
    for v in versions:
        rows = rows_by_version[v]
        k = sum(1 for r in rows if r["verdict"] == "correct")
        per_ratio = {}
        for ratio in ratios:
            rr = [r for r in rows if r["ratio"] == ratio]
            kr = sum(1 for r in rr if r["verdict"] == "correct")
            per_ratio[ratio] = {"correct": kr, "n": len(rr), "wilson": wilson(kr, len(rr))}
        out["versions"][v] = {"correct": k, "n": len(rows), "accuracy": k / len(rows) if rows else None,
                              "wilson": wilson(k, len(rows)), "cluster_bootstrap": boot["accuracy"][v],
                              "per_ratio": per_ratio}
    for x, y in pairs:
        p = paired(rows_by_version[x], rows_by_version[y], rules)
        p["cluster_bootstrap"] = boot["difference"][f"{x}-{y}"]
        out["comparisons"][f"{x} vs {y}"] = p
    exp_boot = cluster_bootstrap(rows_by_version, company_of, rules, versions=versions, pairs=pairs,
                                 tolerance=EXPLORATORY_TOLERANCE)
    out["exploratory"] = {"tolerance": EXPLORATORY_TOLERANCE, "note": "not pre-specified; exploratory only",
                          "comparisons": {}}
    for x, y in pairs:
        p = paired(rows_by_version[x], rows_by_version[y], rules, tolerance=EXPLORATORY_TOLERANCE)
        p["cluster_bootstrap"] = exp_boot["difference"][f"{x}-{y}"]
        out["exploratory"]["comparisons"][f"{x} vs {y}"] = p
    out["bootstrap"] = {"clusters": boot["clusters"], "draws": boot["draws"], "seed": boot["seed"]}
    return out
