"""Secondary metrics and the error taxonomy (manifests/metric_rules.json:
extraction_item, formula, error_taxonomy).

  formula_check(row)        recompute the ratio from the version's OWN reported inputs:
                            consistent / formula_definition / arithmetic / not_checkable
  secondary_metrics(rows)   extraction, value, period, unit, period-label, grounding and
                            formula rates for one version's evaluable records
  prelabel(row)             automatic error labels for one record that is not verified
  annotation sheet          results/<run_id>/eval/error_labels.csv: the automatic labels
                            plus empty columns for a person. A person's labels are final;
                            re-running never overwrites them (docs/error_annotation.md).

Cases: every evaluable record that is not correct (agent failure) and, reported
separately, every "correct but unsupported" record (ratio within tolerance, but
an input is wrong or not where the model cited it: a hidden error).
"""

import csv
import math
import statistics
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Dict, List, Optional

from agent.calculator import RATIOS
from agent.schemas import SCALE_FACTOR
from eval import rules as R

TAXONOMY = ["localization", "concept_mapping", "period_selection", "unit_scale",
            "formula_definition", "arithmetic"]
SEPARATE = ["abstention", "hallucinated_number"]
LABELS = TAXONOMY + SEPARATE


def _div(a, b):
    return None if b == 0 else a / b


# Alternative (wrong) definitions from metric_rules.json -> formula.alternative_definitions.
ALTERNATIVES = {
    "roa": {"net_income / total_assets_end": lambda v: _div(v["net_income"], v["total_assets_end"]),
            "net_income / total_assets_begin": lambda v: _div(v["net_income"], v["total_assets_begin"])},
    "roe": {"net_income / equity_end": lambda v: _div(v["net_income"], v["equity_end"]),
            "net_income / equity_begin": lambda v: _div(v["net_income"], v["equity_begin"])},
    "gross_profit_margin": {
        "(revenue - cost_of_revenue) / cost_of_revenue":
            lambda v: _div(v["revenue"] - v["cost_of_revenue"], v["cost_of_revenue"]),
        "cost_of_revenue / revenue": lambda v: _div(v["cost_of_revenue"], v["revenue"])},
    "current_ratio": {"current_liabilities / current_assets":
                      lambda v: _div(v["current_liabilities"], v["current_assets"])},
}

GROUPS = {"wrong_value": "agent_failure", "abstained": "agent_failure",
          "pipeline_failure": "pipeline_failure"}
CSV_COLUMNS = ["case_id", "group", "version", "filing_id", "ratio", "predicted_ratio",
               "ground_truth_ratio", "relative_error", "formula_check", "evidence",
               "auto_labels", "evidence_flags", "human_labels", "reviewer", "review_note"]
HUMAN_COLUMNS = ["human_labels", "reviewer", "review_note"]


def _finite(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


# --- formula / arithmetic --------------------------------------------------------------

def own_values(row: dict) -> Optional[Dict[str, float]]:
    """The version's own inputs in USD, or None if any input is missing."""
    values = {}
    for item in row.get("items") or []:
        claimed = item.get("claimed") or {}
        if not _finite(claimed.get("value_usd")):
            return None
        values[item["input"]] = claimed["value_usd"]
    return values or None


def formula_check(row: dict, rules: R.Rules) -> dict:
    pred = row.get("predicted_ratio")
    if not _finite(pred):
        return {"result": "no_value"}
    values = own_values(row)
    if values is None or row["ratio"] not in RATIOS:
        return {"result": "not_checkable"}
    fn, names = RATIOS[row["ratio"]]
    if any(n not in values for n in names):
        return {"result": "not_checkable"}
    recomputed, _ = fn(*[values[n] for n in names])
    if recomputed is None:
        return {"result": "not_checkable"}
    if R.within_tolerance(pred, recomputed, rules):
        return {"result": "consistent", "recomputed": recomputed}
    for name, alt_fn in ALTERNATIVES[row["ratio"]].items():
        alt = alt_fn(values)
        if alt is not None and R.within_tolerance(pred, alt, rules):
            return {"result": "formula_definition", "matched": name, "recomputed": recomputed}
    return {"result": "arithmetic", "recomputed": recomputed}


# --- secondary metrics -----------------------------------------------------------------

def _rate(k, n):
    return k / n if n else None


def secondary_metrics(ev_rows: List[dict], rules: R.Rules) -> dict:
    """Item- and formula-level rates over one version's evaluable records."""
    items = [i for r in ev_rows for i in r.get("items") or []]
    reported = [i for i in items if i.get("reported") and (i.get("claimed") or {}).get("value_usd") is not None]
    text_items = [i for i in reported if i.get("origin") == "filing"]

    def count(pool, key):
        return sum(1 for i in pool if (i.get("checks") or {}).get(key) is True)

    checks = [formula_check(r, rules) for r in ev_rows]
    formula = Counter(c["result"] for c in checks)
    with_value = sum(n for k, n in formula.items() if k != "no_value")
    # How far each answer is from the version's own inputs put through the defined formula:
    # 0 for Python (C, C_tool, D); LLM arithmetic shows up here even inside the 1% tolerance.
    consistent = [(r, c) for r, c in zip(ev_rows, checks) if c["result"] == "consistent" and c["recomputed"]]
    deviations = sorted(R.relative_error(r["predicted_ratio"], c["recomputed"]) for r, c in consistent)
    beyond_rounding = sum(1 for r, c in consistent
                          if R.relative_error(r["predicted_ratio"], c["recomputed"]) > 0.001
                          and abs(r["predicted_ratio"] - c["recomputed"]) > rounding_bound(r["predicted_ratio"]))
    hallucinated = sum(1 for i in text_items if i.get("trail") and not i["trail"]["hits_in_cited_statement"])
    return {
        "items_required": len(items),
        "items_reported": len(reported),
        "extraction_accuracy": _rate(sum(1 for i in items if i.get("item_correct")), len(items)),
        "value_accuracy": _rate(count(reported, "value_correct"), len(items)),
        "period_selection_accuracy": _rate(count(reported, "period_correct"), len(reported)),
        "unit_accuracy": _rate(count(text_items, "unit_correct"), len(text_items)) if text_items else None,
        "period_label_accuracy": _rate(count(reported, "period_label_correct"), len(reported)),
        "grounding_rate": _rate(sum(1 for i in text_items if i.get("grounded")), len(text_items))
                          if text_items else None,
        "hallucinated_numbers": hallucinated if text_items else None,
        "formula_checks": dict(formula),
        "formula_accuracy": _rate(with_value - formula.get("formula_definition", 0), with_value),
        "arithmetic_accuracy": _rate(with_value - formula.get("arithmetic", 0), with_value),
        "own_input_deviation_median": statistics.median(deviations) if deviations else None,
        "own_input_deviation_max": deviations[-1] if deviations else None,
        "own_input_deviation_over_0.1pct": sum(1 for d in deviations if d > 0.001),
        "own_input_deviation_over_0.1pct_beyond_rounding": beyond_rounding,
    }


def rounding_bound(value: float) -> float:
    """Half a unit in the last decimal the answer was given with (0.6143 -> 0.00005):
    a difference this small is display rounding, not an arithmetic error."""
    exponent = Decimal(repr(float(value))).as_tuple().exponent
    return 0.5 * 10.0 ** exponent if exponent < 0 else 0.5


# --- automatic labels -------------------------------------------------------------------

def _scale_off(value: float, gt: float) -> bool:
    """Off by a factor of 1,000 / 1,000,000 / 1,000,000,000 (either way)."""
    if not value or not gt:
        return False
    q = abs(value / gt)
    return any(math.isclose(q, k, rel_tol=0.01) or math.isclose(q, 1 / k, rel_tol=0.01)
               for k in (1e3, 1e6, 1e9))


def _fmt(x) -> str:
    if x is None:
        return "-"
    if isinstance(x, float) and x.is_integer():
        x = int(x)
    return f"{x:,}" if isinstance(x, int) else f"{x:,.4g}"


def prelabel(row: dict, rules: R.Rules) -> dict:
    """Suggested taxonomy labels, evidence flags and a one-line evidence note per input."""
    labels, flags, notes = set(), set(), []
    if row["verdict"] == "abstained":
        labels.add("abstention")
    for it in row.get("items") or []:
        name = it["input"]
        truth = it["ground_truth"]
        truth_rows = ", ".join(f"'{r['label']}'" for r in truth["rows"]) or "not shown as a line"
        factor = SCALE_FACTOR[it.get("disclosed_scale") or "units"]
        truth_value = None if truth["value"] is None else truth["value"] / factor
        truth_note = f"truth {_fmt(truth_value)} in {truth_rows}"
        claimed = it.get("claimed") or {}
        if not it.get("reported") or claimed.get("value_usd") is None:
            if row["verdict"] != "abstained":
                labels.add("localization")
            notes.append(f"{name}: not reported; {truth_note}")
            continue
        if it.get("item_correct") and it.get("grounded"):
            continue
        ch, tr = it["checks"], it.get("trail") or {}
        off = _scale_off(claimed["value_usd"], truth["value"])
        if ch.get("unit_correct") is False or off:
            labels.add("unit_scale")
        if not ch.get("period_correct"):
            labels.add("period_selection")
        if not ch.get("value_correct") and ch.get("period_correct") and not off and ch.get("unit_correct") is not False:
            labels.add("concept_mapping" if tr.get("found_anywhere", True) else "localization")
        if tr and not tr.get("hits_in_cited_statement"):
            labels.add("hallucinated_number")  # rules: nowhere in the statement it cites
        if it.get("origin") == "filing" and not it.get("grounded"):
            flags.add("number_not_in_cited_row")
        if it.get("origin") == "filing" and tr.get("label_match") is None:
            flags.add("cited_label_not_found")
        where = [h["label"] for h in tr.get("hits_in_cited_statement", []) if not h["sign_flipped"]]
        notes.append(f"{name}: claimed {_fmt(claimed.get('value_reported'))} {claimed.get('scale')} "
                     f"'{claimed.get('source_label')}' ({claimed.get('period_end')})"
                     + (f", number is in '{where[0]}'" if where and not it.get("grounded") else "")
                     + f"; {truth_note}")
    fc = formula_check(row, rules)
    if fc["result"] in ("formula_definition", "arithmetic"):
        labels.add(fc["result"])
        notes.append(f"ratio: predicted {_fmt(row['predicted_ratio'])}, own inputs give "
                     f"{_fmt(fc['recomputed'])}" + (f" (matches {fc['matched']})" if fc.get("matched") else ""))
    return {"labels": [l for l in LABELS if l in labels], "flags": sorted(flags),
            "formula_check": fc["result"], "notes": "; ".join(notes)}


# --- cases and the annotation sheet ------------------------------------------------------

def case_id(row: dict) -> str:
    return f"{row['version']}|{row['filing_id']}|{row['ratio']}|r{row['repeat_idx']}"


def build_cases(ev_rows: List[dict], rules: R.Rules) -> List[dict]:
    cases = []
    for r in ev_rows:
        if r["verification_status"] == "correct_but_unsupported":
            group = "hidden_error"
        elif r["verdict"] in GROUPS:
            group = GROUPS[r["verdict"]]
        else:
            continue
        p = prelabel(r, rules)
        cases.append({
            "case_id": case_id(r), "group": group, "version": r["version"], "filing_id": r["filing_id"],
            "ratio": r["ratio"], "predicted_ratio": r["predicted_ratio"],
            "ground_truth_ratio": r["ground_truth_ratio"],
            "relative_error": None if r["relative_error"] is None else round(r["relative_error"], 6),
            "formula_check": p["formula_check"], "evidence": p["notes"],
            "auto_labels": ";".join(p["labels"]), "evidence_flags": ";".join(p["flags"]),
        })
    return cases


def parse_labels(text: str) -> List[str]:
    labels = [t.strip() for t in (text or "").replace("|", ";").replace(",", ";").split(";") if t.strip()]
    unknown = [l for l in labels if l not in LABELS]
    if unknown:
        raise ValueError(f"unknown error label(s) {unknown}; allowed: {LABELS}")
    return labels


def read_sheet(path: Path) -> Dict[str, dict]:
    if not Path(path).exists():
        return {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        return {row["case_id"]: row for row in csv.DictReader(f)}


def write_sheet(path: Path, cases: List[dict]) -> List[dict]:
    """Write the sheet, keeping every person-filled column. Cases that no longer
    occur are kept at the end as group "stale" so no review work is lost."""
    old = read_sheet(path)
    rows = []
    for c in cases:
        row = {k: ("" if c.get(k) is None else c.get(k)) for k in CSV_COLUMNS}
        for k in HUMAN_COLUMNS:
            row[k] = (old.get(c["case_id"]) or {}).get(k, "")
        parse_labels(row["human_labels"])  # fail early on a typo
        rows.append(row)
    current = {c["case_id"] for c in cases}
    for cid, row in old.items():
        if cid not in current:
            rows.append(dict({k: row.get(k, "") for k in CSV_COLUMNS}, group="stale"))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return rows


def taxonomy_summary(sheet_rows: List[dict], versions: List[str]) -> dict:
    """Label counts per version and group; a person's labels replace the automatic ones."""
    out = {}
    for group in ("agent_failure", "hidden_error", "pipeline_failure"):
        per_version = {}
        for v in versions:
            rows = [r for r in sheet_rows if r["group"] == group and r["version"] == v]
            labels = Counter()
            confirmed = 0
            for r in rows:
                human = parse_labels(r["human_labels"])
                if human:
                    confirmed += 1
                labels.update(human or parse_labels(r["auto_labels"]))
            per_version[v] = {"cases": len(rows), "confirmed": confirmed,
                              "labels": {l: labels[l] for l in LABELS if labels[l]}}
        out[group] = per_version
    return out
