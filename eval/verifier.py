"""Evidence-grounded verification of one prediction record.

For every (filing x ratio) prediction this builds a trail a person can follow:

  ratio level  predicted vs ground-truth ratio, relative and absolute error, and the
               verdict from the locked rules (eval/rules.py)
  item level   for each input the version reported:
                 checks   value / period / unit against the XBRL ground-truth input
                          (period = the year column the number came from, rules v1.1;
                          the claimed date is a separate period_label check)
                 trail    is the cited number really in the cleaned statement: in the
                          cited row? in which year column? anywhere else?
                 truth    where the ground-truth number sits in the statement
  status       verified / correct_but_unsupported / mismatch / abstained /
               pipeline_failure / preprocessing_failure / not_evaluable

"correct_but_unsupported" is the case the plan warns about: the final ratio is
within tolerance, but at least one input is wrong or cannot be found where the
model says it came from (e.g. two errors that cancel out).

Statement layout (every cleaned filing and toy): row[0] is the line label and
row[1:] are the period columns, current fiscal year first. ``offset`` 0 is the
target year, 1 the year before, 2 two years before. Header rows (row 0, unlabeled
rows of bare years) and text cells (dates, "Fiscal") are never matched as numbers.

Version D takes its inputs from XBRL (``source_label`` "xbrl:<tag>"), not from the
text, so its items have no text trail and no unit check; they are only compared
with the ground truth.
"""

import math
import re
from datetime import date
from typing import Optional

from agent.normalize import parse_number
from agent.schemas import SCALE_FACTOR
from eval import rules as R

# Statement in which each ground-truth concept is looked up.
EXPECTED_STATEMENT = {
    "current_assets": "balance_sheet",
    "current_liabilities": "balance_sheet",
    "total_assets": "balance_sheet",
    "equity": "balance_sheet",
    "revenue": "income_statement",
    "cost_of_revenue": "income_statement",
    "net_income": "income_statement",
}
XBRL_PREFIX = "xbrl:"

VERIFICATION_STATUSES = ("verified", "correct_but_unsupported", "mismatch", "abstained",
                         "pipeline_failure", "preprocessing_failure", "not_evaluable")
_FROM_VERDICT = {"wrong_value": "mismatch", "abstained": "abstained",
                 "pipeline_failure": "pipeline_failure",
                 "preprocessing_failure": "preprocessing_failure", "not_evaluable": "not_evaluable"}


# --- statement search ---------------------------------------------------------------

def norm_label(text) -> str:
    """Lower-case, punctuation and quote styles removed: "Total shareholders' equity"
    and "Total shareholders’ equity:" compare equal."""
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def label_match(claimed, row_label) -> Optional[str]:
    """"exact", "partial" (one label contains the other, whole words) or None."""
    a, b = norm_label(claimed), norm_label(row_label)
    if not a or not b:
        return None
    if a == b:
        return "exact"
    if f" {a} " in f" {b} " or f" {b} " in f" {a} ":
        return "partial"
    return None


def _cell_number(cell) -> Optional[float]:
    """Number in a body cell; None for text cells such as "December 31, 2025" or "Fiscal"."""
    if re.search(r"[A-Za-z]", str(cell or "")):
        return None
    try:
        return parse_number(cell)
    except ValueError:
        return None


_YEAR = re.compile(r"^\s*(19|20)\d\d\s*$")


def _is_header_row(i: int, row: list) -> bool:
    """Row 0, or an unlabeled row whose filled cells are all bare years ("2025")."""
    if i == 0:
        return True
    filled = [c for c in row[1:] if str(c or "").strip()]
    return not norm_label(row[0]) and bool(filled) and all(_YEAR.match(str(c)) for c in filled)


def find_number(statement: Optional[dict], number: float, tol: float = 1e-9) -> list:
    """Every body cell of ``statement`` equal to ``number`` (sign-flipped matches flagged)."""
    hits = []
    if not statement or number is None:
        return hits
    for i, row in enumerate(statement["rows"]):
        if _is_header_row(i, row):
            continue
        for j, cell in enumerate(row[1:]):
            v = _cell_number(cell)
            if v is None:
                continue
            if abs(v - number) <= tol:
                hits.append({"row": i, "offset": j, "label": row[0], "sign_flipped": False})
            elif number != 0 and abs(abs(v) - abs(number)) <= tol:
                hits.append({"row": i, "offset": j, "label": row[0], "sign_flipped": True})
    return hits


def expected_offset(filing_period_end: str, gt_period_end: str) -> int:
    days = (date.fromisoformat(filing_period_end) - date.fromisoformat(gt_period_end)).days
    return round(days / 365.25)


def locate_ground_truth(statement: Optional[dict], gt_value: float, factor: int, offset: int) -> list:
    """Rows whose cell in the ``offset`` column equals the ground-truth value
    (within half of the disclosed rounding unit)."""
    rows = []
    if not statement or gt_value is None:
        return rows
    for i, row in enumerate(statement["rows"]):
        if _is_header_row(i, row) or offset + 1 >= len(row):
            continue
        v = _cell_number(row[offset + 1])
        if v is not None and abs(v * factor - gt_value) <= 0.5 * factor:
            rows.append({"row": i, "label": row[0]})
    return rows


# --- item and record ----------------------------------------------------------------

def _number(value) -> Optional[float]:
    try:
        return parse_number(value)
    except ValueError:
        return None


def verify_item(name: str, item: Optional[dict], gt_input: dict, filing: Optional[dict],
                rules: R.Rules) -> dict:
    concept = gt_input["concept"]
    gt_value = gt_input.get("value")
    statements = (filing or {}).get("statements", {})
    exp_name = EXPECTED_STATEMENT[concept]
    exp_stmt = statements.get(exp_name)
    disclosed = R.disclosed_scale(exp_stmt.get("unit_note")) if exp_stmt else None
    scale_for_tolerance = disclosed or "units"
    factor = SCALE_FACTOR[scale_for_tolerance]
    exp_off = expected_offset(filing["period_end"], gt_input["period_end"]) if filing else None
    truth_rows = locate_ground_truth(exp_stmt, gt_value, factor, exp_off) if filing else []

    out = {
        "input": name,
        "concept": concept,
        "ground_truth": {"value": gt_value, "period_end": gt_input["period_end"],
                         "tag": gt_input.get("tag_used"), "statement": exp_name,
                         "expected_offset": exp_off, "rows": truth_rows},
        "disclosed_scale": disclosed,
    }
    if item is None:
        out.update(reported=False, origin=None, claimed=None, checks=None, trail=None,
                   item_correct=False, grounded=False)
        return out

    origin = "xbrl" if str(item.get("source_label") or "").startswith(XBRL_PREFIX) else "filing"
    reported = _number(item.get("value_reported"))
    value_usd = item.get("value_usd")
    out.update(reported=True, origin=origin, claimed={
        "value_reported": item.get("value_reported"), "scale": item.get("scale"),
        "value_usd": value_usd, "period_end": item.get("period_end"),
        "source_statement": item.get("source_statement"), "source_label": item.get("source_label"),
        "status": item.get("status")})

    value_correct = R.item_value_correct(value_usd, gt_value, scale_for_tolerance) if gt_value is not None else False
    period_label_correct = R.period_label_matches(item.get("period_end"), gt_input["period_end"], rules)
    if origin == "xbrl" or reported is None:
        unit_correct = None
    else:
        unit_correct = disclosed is not None and item.get("scale") == disclosed

    trail = None
    period_from_column = None  # True/False once the text shows which year column the number is in
    grounded = origin == "xbrl"
    if origin == "filing" and reported is not None and filing:
        cited_name = item.get("source_statement")
        cited = statements.get(cited_name)
        label_rows = {}
        if cited:
            for i, row in enumerate(cited["rows"]):
                m = label_match(item.get("source_label"), row[0]) if i else None
                if m:
                    label_rows[i] = m
        hits_cited = find_number(cited, reported)
        in_cited_row = [h for h in hits_cited if h["row"] in label_rows and not h["sign_flipped"]]
        hits_other = {n: find_number(s, reported) for n, s in statements.items() if n != cited_name}
        hits_other = {n: h for n, h in hits_other.items() if h}
        cited_offsets = sorted({h["offset"] for h in in_cited_row})
        grounded = bool(in_cited_row)

        truth_row_idx = {r["row"] for r in truth_rows}
        hits_expected = hits_cited if cited_name == exp_name else find_number(exp_stmt, reported)
        in_truth_rows = [h for h in hits_expected if h["row"] in truth_row_idx and not h["sign_flipped"]]
        same_cell_as_truth = any(h["offset"] == exp_off for h in in_truth_rows)

        # Period (rules v1.1): which year column the number came from. Evidence in order:
        # the cited row, the ground-truth row, any other cell holding the number.
        anywhere = [h for h in hits_cited if not h["sign_flipped"]] + \
                   [h for hs in hits_other.values() for h in hs if not h["sign_flipped"]]
        for basis, evidence in (("cited_row", in_cited_row), ("truth_row", in_truth_rows),
                                ("elsewhere", anywhere)):
            if evidence:
                break
        else:
            basis, evidence = None, []
        column_offsets = sorted({h["offset"] for h in evidence})
        if evidence:
            period_from_column = exp_off in column_offsets
        other_year_value = period_from_column is False

        best_label = "exact" if "exact" in label_rows.values() else ("partial" if label_rows else None)
        trail = {
            "cited_statement_exists": cited is not None,
            "label_match": best_label,
            "label_rows": sorted(label_rows),
            "in_cited_row": grounded,
            "cited_row_offsets": cited_offsets,
            "hits_in_cited_statement": hits_cited,
            "hits_in_other_statements": hits_other,
            "found_anywhere": bool(hits_cited) or bool(hits_other),
            "same_cell_as_truth": same_cell_as_truth,
            "column_evidence": basis,
            "column_offsets": column_offsets,
            "other_year_value": other_year_value,
        }

    if period_from_column is None:  # number nowhere in the text, or an XBRL item: the date decides
        period_correct, period_basis = period_label_correct, "label"
    else:
        period_correct, period_basis = period_from_column, "column"
    checks = {"value_correct": value_correct, "period_correct": period_correct,
              "period_basis": period_basis, "period_label_correct": period_label_correct,
              "unit_correct": unit_correct}
    item_correct = value_correct and period_correct and unit_correct is not False
    out.update(checks=checks, trail=trail, item_correct=item_correct, grounded=grounded)
    return out


def _finite(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _errors(pred, gt):
    """(relative, absolute) error, None where undefined (keeps the output valid JSON)."""
    if not (_finite(pred) and _finite(gt)):
        return None, None
    rel = R.relative_error(pred, gt)
    return (rel if math.isfinite(rel) else None), R.absolute_error(pred, gt)


def verify_record(pred: dict, gt_record: Optional[dict], filing: Optional[dict], rules: R.Rules) -> dict:
    """One prediction row -> one verification row (see module docstring)."""
    gt_status = gt_record["ground_truth_status"] if gt_record else "missing"
    gt_ratio = gt_record.get("ground_truth_ratio") if gt_record else None
    verdict = R.verdict(pred["status"], pred.get("predicted_ratio"), gt_status, gt_ratio, rules)
    rel, abs_ = _errors(pred.get("predicted_ratio"), gt_ratio)

    items = []
    if gt_record and gt_status == R.GT_EVALUABLE_STATUS:
        reported = pred.get("items") or {}
        items = [verify_item(inp["input"], reported.get(inp["input"]), inp, filing, rules)
                 for inp in gt_record["inputs"]]
    items_all_correct = bool(items) and all(i["item_correct"] for i in items)
    trail_complete = bool(items) and all(i["grounded"] for i in items)

    if verdict == "correct":
        status = "verified" if items_all_correct and trail_complete else "correct_but_unsupported"
    else:
        status = _FROM_VERDICT[verdict]

    return {
        "run_id": pred.get("run_id"), "version": pred["version"], "filing_id": pred["filing_id"],
        "company": pred["company"], "ratio": pred["ratio"], "split": pred["split"],
        "repeat_idx": pred["repeat_idx"],
        "status": pred["status"], "predicted_ratio": pred.get("predicted_ratio"),
        "ground_truth_status": gt_status, "ground_truth_ratio": gt_ratio,
        "relative_error": rel, "absolute_error": abs_,
        "verdict": verdict, "verification_status": status,
        "items_all_correct": items_all_correct, "trail_complete": trail_complete,
        "items": items,
        "rules_version": rules.version,
    }
