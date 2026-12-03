# Error annotation guide

Every record that is not verified gets a row in
`results/<run_id>/eval/error_labels.csv`. `python -m eval.run` fills in the evidence
and suggests labels; **a person confirms or corrects each row, and the person's
labels are final** (metric rules, `error_taxonomy.procedure`).

## Which records are cases

| group | meaning | counted in |
|---|---|---|
| `agent_failure` | evaluable record whose final ratio is wrong, or the version abstained | error taxonomy |
| `hidden_error` | ratio within the 1% tolerance, but an input is wrong or not in the row the model cited | reported separately: shows what the tolerance hides |
| `pipeline_failure` | parse failure, truncation, refusal, API error, no tool call | failure counts only |
| `stale` | a case from an earlier run of the script that no longer occurs; kept so no review is lost | nothing |

Only the headline set is annotated (test split, repeat 1).

## Labels (multi-label: use every one that applies)

| label | use when |
|---|---|
| `localization` | the model did not find the right statement or line at all (input missing, or the number is nowhere in the filing) |
| `concept_mapping` | the model took a number from the wrong line item, e.g. net income including non-controlling interests instead of the amount attributable to the parent |
| `period_selection` | the number comes from another year's column |
| `unit_scale` | thousands / millions / billions mixed up |
| `formula_definition` | the inputs are right but a different formula was used, e.g. ROE on ending equity instead of the average |
| `arithmetic` | inputs and formula are right but the calculation itself is wrong |
| `abstention` | the version returned no number (tracked separately; not a hallucination) |
| `hallucinated_number` | a reported number appears nowhere in the statement it cites (tracked separately) |

Evidence flags (not labels, filled automatically): `number_not_in_cited_row` means the
number exists but not in the row whose label the model gave. `cited_label_not_found`
means the cited label is not in the cited statement.

## How to review a row

1. Read `evidence`. For each wrong input it shows what the model claimed (number,
   scale, label, date), where that number really is, and the ground-truth number
   and its row. `formula_check` says whether the model's own inputs reproduce its
   ratio (`consistent`), match a wrong formula (`formula_definition`), or neither
   (`arithmetic`).
2. If needed, open the cleaned filing `data/cleaned_filings/<filing_id>.json` or the
   SEC link in `manifests/filing_manifest.json`.
3. Write your labels in `human_labels`, separated by `;` (e.g.
   `concept_mapping;hallucinated_number`), even when you agree with `auto_labels`.
   Fill `reviewer` with your name. Use `review_note` for anything unusual, for
   example if you think the ground truth itself is questionable.
4. Run `python -m eval.run` again. The summary then counts your labels and shows how
   many rows are confirmed. A typo in a label stops the script with the list of
   allowed labels.

Editing in Excel or Numbers is fine; keep the file as CSV (UTF-8). Do not edit the
other columns: they are regenerated on every run, while `human_labels`, `reviewer`
and `review_note` are kept.
