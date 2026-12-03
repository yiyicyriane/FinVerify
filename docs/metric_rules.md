# Metric rules (v1.1)

These rules decide when a prediction counts as correct. Version v1 was fixed
**before** any accuracy number on the test split was computed; the git commit that
added this file and `manifests/metric_rules.json` is the record of that. One
secondary rule was changed afterwards (v1.1, see the change log at the end); the
headline accuracy rule has not changed. The JSON file is what the code reads
(`eval/rules.py`); this page explains the choices.

They replace the draft in `manifests/experiment_config.json -> proposed_metric_rules`
and keep its substance: same denominator for every version, abstentions and
failures count as not correct but are reported separately, 1% relative tolerance.

## What is scored

| Item | Rule |
|---|---|
| Unit of analysis | one (filing x ratio) record, joined to ground truth on `filing_id` + `ratio` |
| Headline set | run `2026-11-27_qwen3-8b_main`, split `test`, repeat 1: 13 filings x 4 ratios = 52 records per version |
| Robustness | same set without AAPL (48 records); repeats 1-3 for run-to-run stability |
| Never in results | the dev filing `AAPL_2025-09-27_10K` (used to write the prompts) and the toy filings (sanity check only) |

## When a ratio is correct

- **Relative error <= 1%**: `|pred - gt| / |gt| <= 0.01`.
- **Near zero**: when `|gt| < 0.01`, relative error blows up, so use
  **absolute error <= 0.0001** instead. Both rules give the same threshold at
  `|gt| = 0.01`, so there is no jump at the boundary. The smallest ground-truth
  ratio in our sample is ROA 0.029, so this case does not occur here; it is written
  down so the rule does not change after the fact.
- Both errors are reported for every record.
- **No rescaling**: ratios are decimals (0.25, not 25). A value 100x off is wrong.
- **Sensitivity**: accuracy is also reported at 0.1%, 0.5%, 1%, 2% and 5% relative
  tolerance, to show whether the conclusions depend on the 1% choice.

Why 1%: the inputs are disclosed in millions, so rounding moves a ratio by far less
than 0.1%. 1% is loose enough to forgive rounding and display precision (LLM
answers are often rounded, e.g. to 4 decimals) but tight enough that a wrong input
line or a wrong period almost always fails.

## Status of a prediction -> verdict

| Prediction status | Verdict | Counts as correct? |
|---|---|---|
| `ok`, `low_confidence_negative_equity` | `correct` if within tolerance, else `wrong_value` | only if within tolerance |
| `undefined_division` (ground truth has a value) | `wrong_value` | no |
| `missing_input`, `unit_mismatch` (incl. A answering null) | `abstained` | no, and reported as abstention rate |
| `parse_failure`, `truncated`, `refusal`, `api_error`, `no_tool_call` | `pipeline_failure` | no, reported separately |
| `leak_check_failed` | `preprocessing_failure` | not an agent error |
| ground truth not `available` | `not_evaluable` | excluded, lowers coverage |
| any other status | the code stops with an error | never guessed |

## Numbers reported

- **Conditional accuracy** (headline) = correct / evaluable records. A record is
  evaluable when its ground truth is `available` and its filing passed preprocessing.
  This is decided per filing, so all versions share one denominator.
- **End-to-end accuracy** = correct / all selected records.
- **Coverage** = filings with all 4 records evaluable / filings selected.
- **Answer rate** and **selective accuracy** (correct / records with a value): these
  separate an honest "not found" from a confident wrong number.
- **Failure buckets**: ground-truth mapping failure, preprocessing failure, agent
  failure. Only agent failures enter the error taxonomy.

## Secondary metrics (per input item)

- **Value correct**: within half of the statement's disclosed rounding unit
  (read from the cleaned filing's unit note, e.g. $0.5 million for "In millions").
- **Period correct** (v1.1): the number was taken from the target year's column.
  The column is read from the cited row; if the number is not there, from the
  ground-truth row; otherwise from any other cell that holds the number. Only when
  the number appears nowhere in the text (or comes from XBRL, as in D) does the
  claimed date decide.
- **Period label correct** (separate metadata check): claimed period end within
  7 days of the ground-truth period end (52/53-week fiscal years end on different
  days). Reported on its own; it does not make an input wrong.
- **Unit correct**: claimed scale equals the statement's disclosed scale.
- **Extraction accuracy**: all three correct. The concept is judged through the
  value: the right number from the target line.
- **Formula accuracy**: recompute the ratio from the version's own items with the
  defined formula. A match means the formula and arithmetic are right. A match with a
  listed alternative (e.g. ROE on ending equity only) is a formula error. Neither is
  an arithmetic error.

## Error taxonomy

Multi-label: localization, concept mapping, period selection, unit/scale,
formula/definition, arithmetic. Abstention and hallucinated numbers (a number that
appears nowhere in the statement it cites) are counted separately. The code proposes
labels from the verification trail; a person checks every agent-failure case and
that label is final.

## Controls

- **Known-answer toys**: value-only check, the same rule as
  `experiments/sanity_summary.py`; status agreement shown as an extra column.
- **Oracle D**: must be 100%, otherwise the calculator or scoring is broken.
- **Negative control**: score every prediction against every other company's ground
  truth for the same ratio. The share judged correct is the false-positive rate,
  expected near 0.
- **Naive baseline**: predict the median of the same ratio over the other companies'
  test filings (leave one company out). The plan said "industry median", but the 7
  companies are in 7 different SIC industries, so no in-sample industry median exists,
  and an outside benchmark would add an unverified data source.

## Statistics

95% Wilson intervals per version and ratio; exact McNemar tests for A vs C, B vs C
and A vs B on paired records; a company-level cluster bootstrap (10,000 draws,
seed 7380). With only 7 companies the bootstrap is rough, and records within a
company are not independent. These are limitations. Every p-value is reported next
to the accuracy difference and its interval.

## Change log

| Version | Date | Change | Why |
|---|---|---|---|
| v1 | 2026-12-01 | Rules locked before scoring | |
| v1.1 | 2026-12-01, after the first results | "Period correct" is decided by the year column of the number; the claimed date became a separate "period label" check | HD's income statement header says only "Fiscal 2024", with no date. Models took the right year's number but wrote a guessed date (2024-12-31 instead of 2025-02-02), which v1 counted as a period error. The plan defines period selection as not using another year's number, which v1.1 measures. Headline accuracy is unaffected; only the secondary metrics and the verified / correct-but-unsupported split change. |
