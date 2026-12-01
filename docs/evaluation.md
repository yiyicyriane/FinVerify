# Evaluation: how the scoring works

`python -m eval.run` turns one experiment run into every number in the report. It
calls no model and no network, uses the standard library only, and gives the same
output every time (the bootstrap has a fixed seed).

## Inputs and outputs

```
results/<run_id>/predictions.jsonl   (experiments)      ┐
data/ground_truth.json               (XBRL ground truth) ├─> eval.run ─> results/<run_id>/eval/
data/cleaned_filings/*.json          (agent input text)  │      summary.md         all tables
manifests/metric_rules.json          (locked rules)      │      summary.json       the same, machine-readable
experiments/toy_filings/expected.json (toy answers)      ┘      error_labels.csv   error cases + reviewers' labels
                                                                 verification.jsonl evidence trails (not committed)
```

## Modules (in pipeline order)

| Module | Job |
|---|---|
| `eval/rules.py` | Loads the locked rules and applies them to one record: tolerance (1% relative, absolute near 0), status -> verdict, disclosed scale, item value and period-date checks. No metrics. |
| `eval/verifier.py` | Evidence trail per prediction. For each input: value / period / unit against the ground truth, whether the number is in the cited row and which year column, where the true number sits. Status: `verified`, `correct_but_unsupported`, `mismatch`, `abstained`, `pipeline_failure`, `preprocessing_failure`, `not_evaluable`. |
| `eval/metrics.py` | Headline metrics: conditional and end-to-end accuracy, per ratio, coverage, failure buckets, answer rate, selective accuracy, error sizes, tolerance sensitivity, robustness row; renders `summary.md`. |
| `eval/error_taxonomy.py` | Formula check (recompute from the version's own inputs), secondary metrics, automatic multi-labels, the annotation sheet (a person's labels are kept and override). |
| `eval/controls.py` | Toy known-answer check, negative control, naive baseline, run-to-run stability. |
| `eval/stats.py` | Wilson intervals, exact McNemar tests, company-level cluster bootstrap. |
| `eval/run.py` | Command line entry point; wires the above together. |

## What "verified" means

A record is **verified** when the final ratio is within tolerance **and** every
input is right (value, year column, scale) **and** each number is found in the row
the model cited. **Correct but unsupported** means the ratio passed the tolerance
but one of those checks failed, e.g. net income including non-controlling interests
(0.9% off, inside 1%) or a number taken from a different row than the label cited.
These are reported as hidden errors next to the error taxonomy.

The period of an input is judged by the year column its number came from (rules
v1.1). The date the model wrote is checked separately as a metadata label, because
some statements show only "Fiscal 2024" without a date.

## Reviewing error cases

After a run, open `results/<run_id>/eval/error_labels.csv`, fill `human_labels`,
`reviewer` and `review_note`, and run `python -m eval.run` again. Details and label
definitions: [error_annotation.md](error_annotation.md).

## Scoring another run

```bash
python -m eval.run --run-id <run_id>      # e.g. a re-run with another model
```

The run must contain the test-split filings of the selection; the headline
definition (split, repeat, versions) comes from `manifests/metric_rules.json`.

## Tests

`tests/test_eval_rules.py`, `test_eval_verifier.py`, `test_eval_taxonomy.py`,
`test_eval_controls.py`, `test_eval_stats.py`: hand-made cases and toy filings with
deliberate mistakes, textbook values for the statistics, and two checks on the real
run (the oracle D is verified on all 52 headline records and all 24 toy records).

## Known limitations

* 13 filings, 7 companies: intervals are wide and the bootstrap has only 7 clusters.
* Records of one filing and filings of one company are not independent; the exact
  McNemar test assumes independent pairs.
* Repeats are identical (temperature 0, fixed seed), so they add no sampling information.
* The evidence trail relies on the cleaned statement layout (label in the first
  column, current year first). That holds for every filing in the sample.
* The evaluation reads the committed cleaned statements; if they are removed from
  the repository, regenerate them first (data/README.md).
