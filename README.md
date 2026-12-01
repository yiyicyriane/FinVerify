# FinVerify

**Research question:** does structured extraction plus deterministic calculation
compute financial ratios from SEC 10-K filings more accurately than asking an LLM
directly? Four controlled versions (A direct LLM, B extraction + LLM arithmetic,
C extraction + Python calculator, D oracle with XBRL inputs) compute Current Ratio,
Gross Profit Margin, ROA and ROE for 14 filings of 7 companies. Every answer is
checked against SEC XBRL ground truth, with an evidence trail back to the line of
the statement each number came from.

## Repository map

| Path | What it is | Docs |
|---|---|---|
| `data/` | SEC download, ground-truth builder, statement cleaning | [data/README.md](data/README.md) |
| `agent/` | versions A / B / C / C_tool / D, prompts, shared calculator | [docs/experiments.md](docs/experiments.md) |
| `experiments/` | experiment runner, toy filings with known answers | [docs/experiments.md](docs/experiments.md) |
| `eval/` | verifier, metrics, error taxonomy, controls, statistics | [docs/evaluation.md](docs/evaluation.md) |
| `manifests/` | filing manifest, experiment config, locked metric rules | [docs/metric_rules.md](docs/metric_rules.md) |
| `results/` | compact predictions per run and their evaluation | |
| `docs/` | design notes and manual verification records | |
| `tests/` | offline tests (no model, no network) | |

## Team and division of work

| Member | Part | Main files |
|---|---|---|
| Qiuyao Cheng | Filing manifest and ground truth from SEC XBRL: fetching, matching, validation, manual verification | `data/fetch_filings_meta.py`, `data/fetch_xbrl.py`, `data/match_ground_truth.py`, `data/validate_gt.py`, `docs/ground_truth_verification.md` |
| Yanyan Liang | Data cleaning: extracting the three statements from the 10-K HTML, manual spot checks | `data/clean_filing.py`, `data/cleaned_filings/`, `docs/cleaning_verification.md` |
| Yun Yang | Experiments: versions A / B / C / C_tool / D, prompts, runner, toy filings | `agent/`, `experiments/`, `docs/experiments.md` |
| Yiyi Wang | Evaluation and analysis: metric rules, verifier, metrics, error taxonomy, controls, statistics, figures | `eval/`, `docs/metric_rules.md`, `docs/evaluation.md` |

## Setup

```bash
pip install -r requirements.txt                    # Python >= 3.10
python -m unittest discover -s tests -t .          # offline, no model needed
```

The data pipeline and the evaluation use the standard library only; matplotlib is
needed only for the figures. Ollama is needed only to re-run the LLM versions (see
Experiments below).

## Reproduce the results

1. **Ground truth and cleaning** (network, SEC requires a contact in the User-Agent):
   see [data/README.md](data/README.md). Raw SEC downloads are cached in `data/raw/`
   and not committed; the filing URLs are in `manifests/filing_manifest.json`.
2. **Experiments** (local model; on an RTX 4060 laptop GPU about 22 minutes for the
   primary repeat and about an hour for all three):
   see [docs/experiments.md](docs/experiments.md).
3. **Evaluation** (no model, no network, about a second):

   ```bash
   python -m eval.run
   ```

   This scores the headline run named in `manifests/metric_rules.json` and writes
   `results/<run_id>/eval/summary.md` (all tables), `summary.json`,
   `error_labels.csv` (error cases with the reviewers' labels) and
   `verification.jsonl` (one evidence trail per prediction; regenerated, not
   committed). The exit code is 1 if the oracle D is not 100%.
4. **Figures** for the report and slides (needs matplotlib from `requirements.txt`):

   ```bash
   python -m eval.figures
   ```

   Writes four PNGs to `results/<run_id>/eval/figures/`; every number in them is
   also in `summary.md`.

## Experiments (versions A / B / C / C_tool / D)

Four controlled versions that compute the same financial ratios from the same
cleaned 10-K statements and are scored against the same XBRL ground truth.
Design, commands and the predictions format for the analysis:
[docs/experiments.md](docs/experiments.md). Ground truth and cleaning:
[data/README.md](data/README.md).

```bash
python -m experiments.run --run-id d-check --versions D --filings all,toy
```

The LLM versions run on a free local model: install [Ollama](https://ollama.com)
and `ollama pull qwen3:8b` (no API key, no cost). Raw responses are written to
`runs/` (gitignored); compact predictions to `results/`.

## Evaluation

Scoring rules were locked before any test-split accuracy was computed
([docs/metric_rules.md](docs/metric_rules.md), with a change log). The evaluation
reports, per version:

* **Primary:** final ratio accuracy at 1% relative tolerance, with coverage,
  end-to-end accuracy, answer rate and a tolerance sensitivity table.
* **Evidence-grounded verification:** each input is traced to the cited row and
  year column of the cleaned statement; a ratio that is right for the wrong reason
  is reported as *correct but unsupported*.
* **Secondary:** extraction, period, unit, formula and arithmetic accuracy.
* **Error taxonomy:** every error case is labelled (multi-label) and confirmed by a
  person ([docs/error_annotation.md](docs/error_annotation.md)).
* **Controls:** known-answer toy filings, negative control with mismatched ground
  truth, a naive leave-one-company-out baseline, the oracle D, run-to-run stability.
* **Statistics:** Wilson intervals, exact McNemar tests and a company-level cluster
  bootstrap.

Module guide: [docs/evaluation.md](docs/evaluation.md).

## Data sources

SEC EDGAR: the Submissions API (filing metadata), the Company Facts API (XBRL
ground truth) and the 10-K documents themselves. No data is downloaded by the
evaluation; it reads the committed ground truth, cleaned statements and predictions.

## AI tool use

Claude Code (Anthropic) helped write the code, tests and documentation for the
experiments (`agent/`, `experiments/`) and the evaluation (`eval/`). Design
decisions, the metric rules and the error labels were made and checked by the team.
