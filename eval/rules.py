"""The locked scoring rules as small pure functions.

Everything here comes from ``manifests/metric_rules.json`` (explained in
``docs/metric_rules.md``). This module only answers "is this one prediction
correct, and in which category does it fall"; it never reads a predictions file
and never computes an accuracy. Metrics, the verifier and the controls build on it.

  within_tolerance(pred, gt)       ratio-level correctness (1% relative, absolute near 0)
  verdict(status, pred, gt_...)    one record -> correct / wrong_value / abstained / ...
  toy_correct(pred, expected)      known-answer check on the toy filings
  disclosed_scale(unit_note)       "(In millions, except ...)" -> "millions"
  item_value_correct(...)          extracted number vs ground-truth input value
  period_label_matches(...)        claimed period end vs ground-truth period end
"""

import json
import math
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Dict, Optional

from agent.schemas import SCALE_FACTOR

ROOT = Path(__file__).resolve().parent.parent
RULES_PATH = ROOT / "manifests" / "metric_rules.json"

VERDICTS = ("correct", "wrong_value", "abstained", "pipeline_failure",
            "preprocessing_failure", "not_evaluable")
GT_EVALUABLE_STATUS = "available"


class UnknownStatus(ValueError):
    """A prediction status that the locked rules do not cover."""


@dataclass(frozen=True)
class Rules:
    version: str
    relative: float
    near_zero_threshold: float
    absolute_when_near_zero: float
    epsilon: float
    sensitivity: tuple
    status_category: Dict[str, str]   # prediction status -> category name in metric_rules.json
    period_max_days: int
    raw: dict                         # the whole JSON, for the parts later phases need


def load_rules(path: Path = RULES_PATH) -> Rules:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    tol = raw["ratio_tolerance"]
    if not math.isclose(tol["absolute_when_near_zero"], tol["relative"] * tol["near_zero_threshold"]):
        raise ValueError("absolute_when_near_zero must equal relative x near_zero_threshold "
                         "(otherwise the rule jumps at the near-zero boundary)")
    status_category = {}
    for category, statuses in raw["prediction_status"].items():
        if not isinstance(statuses, list):
            continue  # descriptive entries such as "unknown_status"
        for status in statuses:
            if status in status_category:
                raise ValueError(f"status {status!r} is listed in two categories")
            status_category[status] = category
    return Rules(
        version=raw["version"],
        relative=tol["relative"],
        near_zero_threshold=tol["near_zero_threshold"],
        absolute_when_near_zero=tol["absolute_when_near_zero"],
        epsilon=tol["float_epsilon"],
        sensitivity=tuple(raw["sensitivity_relative_tolerances"]),
        status_category=status_category,
        period_max_days=raw["extraction_item"]["period_max_days"],
        raw=raw,
    )


def _finite(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def absolute_error(pred: float, gt: float) -> float:
    return abs(pred - gt)


def relative_error(pred: float, gt: float) -> float:
    if gt == 0:
        return 0.0 if pred == 0 else math.inf
    return abs(pred - gt) / abs(gt)


def within_tolerance(pred, gt: float, rules: Rules, relative: Optional[float] = None) -> bool:
    """True if ``pred`` counts as the same ratio as ``gt``.

    ``relative`` overrides the tolerance for the sensitivity analysis; the near-zero
    absolute tolerance scales with it (relative x threshold) so the rule stays continuous.
    """
    if not _finite(gt):
        raise ValueError(f"ground-truth ratio must be a finite number, got {gt!r}")
    if not _finite(pred):
        return False
    rel_tol = rules.relative if relative is None else relative
    if abs(gt) < rules.near_zero_threshold:
        return absolute_error(pred, gt) <= rel_tol * rules.near_zero_threshold + rules.epsilon
    return relative_error(pred, gt) <= rel_tol + rules.epsilon


def verdict(status: str, pred, gt_status: str, gt_ratio, rules: Rules,
            relative: Optional[float] = None) -> str:
    """Classify one (filing x ratio) prediction. Raises UnknownStatus for unlisted statuses."""
    if gt_status != GT_EVALUABLE_STATUS:
        return "not_evaluable"
    category = rules.status_category.get(status)
    if category is None:
        raise UnknownStatus(f"prediction status {status!r} is not covered by metric rules {rules.version}")
    if category in ("preprocessing_failure", "pipeline_failure", "abstained"):
        return category
    if category == "no_value_given":
        return "wrong_value"  # e.g. undefined_division although the true denominator is not 0
    # category == "scored_by_value"
    return "correct" if within_tolerance(pred, gt_ratio, rules, relative) else "wrong_value"


def toy_correct(pred, expected, rules: Rules) -> bool:
    """Value-only known-answer check (same rule as experiments/sanity_summary.py)."""
    if expected is None:
        return pred is None
    return within_tolerance(pred, expected, rules)


_SCALE_WORD = re.compile(r"\b(thousands|millions|billions)\b", re.IGNORECASE)


def disclosed_scale(unit_note: Optional[str]) -> Optional[str]:
    """Scale a statement says it uses. The first scale word wins, because notes read
    like "In millions, except number of shares, which are reflected in thousands".
    None if there is no note at all; "units" if the note names no scale."""
    if not unit_note or not unit_note.strip():
        return None
    match = _SCALE_WORD.search(unit_note)
    return match.group(1).lower() if match else "units"


def item_value_correct(value_usd, gt_value: float, scale: str) -> bool:
    """Extracted value equals the ground-truth input up to the disclosed rounding unit."""
    if scale not in SCALE_FACTOR:
        raise ValueError(f"unknown scale: {scale!r}")
    if not _finite(value_usd):
        return False
    return abs(value_usd - gt_value) <= 0.5 * SCALE_FACTOR[scale]


def _iso(d) -> Optional[date]:
    try:
        return date.fromisoformat(d)
    except (TypeError, ValueError):
        return None


def period_label_matches(claimed: Optional[str], gt_period_end: str, rules: Rules) -> bool:
    """Claimed period end within 7 days of the ground truth (52/53-week fiscal years).

    Since rules v1.1 this is the separate "period label" check. Whether the right
    period was used is decided by the year column of the number (eval/verifier.py);
    this date check decides only when the number cannot be found in the text.
    """
    a, b = _iso(claimed), _iso(gt_period_end)
    if a is None or b is None:
        return False
    return abs((a - b).days) <= rules.period_max_days
