"""Figures for the report and slides, drawn from the evaluation outputs.

  python -m eval.figures                 # needs matplotlib (requirements.txt, optional)
  python -m eval.figures --run-id <run_id>

Reads results/<run_id>/eval/summary.json and verification.jsonl (runs eval.run
first if they are missing) and writes PNG files to results/<run_id>/eval/figures/:

  fig1_accuracy.png     final ratio accuracy per version: verified vs correct but
                        unsupported, 95% Wilson interval, naive baseline
  fig2_tolerance.png    accuracy against the tolerance (0.1% ... 5%)
  fig3_errors.png       confirmed error labels: ratio wrong vs hidden errors
  fig4_arithmetic.png   each answer's distance from its own inputs put through the formula

Every number in a figure is also in summary.md (the table view of these charts).
Static light-mode images for print and slides. Colors: the first three slots of a
validated categorical palette (blue, orange, aqua; colorblind-checked) plus gray for
reference marks; text never uses a series color.
"""

import argparse
import json
import random
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Patch, Rectangle  # noqa: E402
from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator  # noqa: E402

from eval import rules as R  # noqa: E402
from eval.error_taxonomy import formula_check  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

SURFACE, INK, INK2, MUTED = "#fcfcfb", "#0b0b0b", "#52514e", "#898781"
GRID, BASELINE, REFERENCE = "#e1e0d9", "#c3c2b7", "#b5b3ab"
BLUE, ORANGE, AQUA = "#2a78d6", "#eb6834", "#1baf7a"
DPI = 200
PX = DPI / 96  # one CSS pixel in output pixels


def _style():
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["Helvetica Neue", "Helvetica", "Arial", "DejaVu Sans"],
        "font.size": 8.5, "text.color": INK, "axes.labelcolor": INK2,
        "axes.edgecolor": BASELINE, "axes.linewidth": 0.6, "axes.facecolor": SURFACE,
        "figure.facecolor": SURFACE, "savefig.facecolor": SURFACE,
        "xtick.color": INK2, "ytick.color": INK2, "xtick.labelcolor": INK2, "ytick.labelcolor": INK,
        "xtick.major.size": 0, "ytick.major.size": 0, "xtick.major.pad": 4, "ytick.major.pad": 6,
        "axes.spines.top": False, "axes.spines.right": False,
        "legend.frameon": False, "legend.fontsize": 8, "legend.handlelength": 1.2,
    })


def _title(fig, title, subtitle):
    fig.text(0.012, 0.975, title, ha="left", va="top", fontsize=11, fontweight="semibold", color=INK)
    fig.text(0.012, 0.905, subtitle, ha="left", va="top", fontsize=8.5, color=INK2)


def _grid(ax, axis="x"):
    ax.grid(axis=axis, color=GRID, linewidth=0.6, linestyle="-")
    ax.set_axisbelow(True)


def _px_to_data(ax, px):
    """(dx, dy) in data units for ``px`` CSS pixels on this axes."""
    inv = ax.transData.inverted()
    (x0, y0), (x1, y1) = inv.transform([(0, 0), (px * PX, px * PX)])
    return abs(x1 - x0), abs(y1 - y0)


def _hbar(ax, y, x0, x1, height, color, round_end=True, radius_px=4):
    """Horizontal bar: square at the baseline, 4px rounded data end."""
    width = x1 - x0
    if width <= 0:
        return
    rx, ry = _px_to_data(ax, radius_px)
    if not round_end or width <= 2 * rx:
        ax.add_patch(Rectangle((x0, y - height / 2), width, height, color=color, linewidth=0))
        return
    ax.add_patch(FancyBboxPatch((x0, y - height / 2), width, height, linewidth=0, color=color,
                                boxstyle=f"round,pad=0,rounding_size={rx}", mutation_aspect=ry / rx))
    ax.add_patch(Rectangle((x0, y - height / 2), width - rx, height, color=color, linewidth=0))


def _bar_height(ax, n_rows, px=16):
    """Bar thickness in data units for ``px`` CSS pixels (cap 24px)."""
    return _px_to_data(ax, min(px, 24))[1]


def _save(fig, out_dir, name):
    path = out_dir / name
    fig.savefig(path, dpi=DPI)
    plt.close(fig)
    return path


def _pct(x):
    return f"{100 * x:.1f}%"


# --- figure 1 ------------------------------------------------------------------------------

def fig_accuracy(summary, out_dir):
    head, st = summary["headline"], summary["statistics"]
    base = summary["controls"]["naive_baseline"]
    versions = list(head["versions"])
    labels = {"A": "A  Direct LLM", "B": "B  Extract + LLM math", "C": "C  Extract + Python",
              "C_tool": "C_tool  Extract + tool call", "D": "D  Oracle (XBRL inputs)"}
    rows = versions + ["baseline"]
    fig = plt.figure(figsize=(6.6, 3.3), dpi=DPI)
    ax = fig.add_axes([0.255, 0.25, 0.70, 0.52])
    ax.set_xlim(0, 1.24)
    ax.set_ylim(len(rows) - 0.5, -0.5)
    h = _bar_height(ax, len(rows))
    gap = _px_to_data(ax, 2)[0]
    for i, v in enumerate(versions):
        s = head["versions"][v]
        n = s["n_evaluable"]
        verified = s["verification_status"].get("verified", 0) / n
        correct = s["correct"] / n
        hidden = correct - verified
        _hbar(ax, i, 0, verified, h, BLUE, round_end=hidden <= 0)
        if hidden > 0:
            _hbar(ax, i, verified + gap, correct, h, ORANGE)
        lo, hi = st["versions"][v]["wilson"]
        ax.plot([lo, hi], [i, i], color=INK2, linewidth=0.9, solid_capstyle="butt", zorder=3)
        for x in (lo, hi):
            ax.plot([x, x], [i - h * 0.35, i + h * 0.35], color=INK2, linewidth=0.9, zorder=3)
        ax.text(max(hi, correct) + 0.015, i, f"{_pct(correct)}  ({s['correct']}/{n})", va="center",
                ha="left", fontsize=8.5, color=INK)
    j = len(versions)
    ax.text(0.015, j, f"{_pct(base['accuracy'])}  ({base['correct']}/{base['n']})  "
            f"median error {100 * base['median_relative_error']:.0f}%", va="center", ha="left",
            fontsize=8.5, color=INK2)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([labels.get(v, v) for v in versions] + ["Naive baseline"])
    ax.xaxis.set_major_locator(FixedLocator([0, 0.2, 0.4, 0.6, 0.8, 1.0]))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f"{100 * x:.0f}%"))
    ax.spines["left"].set_visible(False)
    _grid(ax, "x")
    ax.legend(handles=[Patch(color=BLUE, label="Verified: every input right and in the cited row"),
                       Patch(color=ORANGE, label="Correct but unsupported: within 1%, an input wrong"),
                       Line2D([], [], color=INK2, linewidth=0.9, label="95% Wilson interval")],
              loc="upper left", bbox_to_anchor=(-0.345, -0.12), ncol=2, fontsize=7.5, columnspacing=1.6)
    _title(fig, "Final ratio accuracy by version",
           f"{head['records_evaluable']} test records per version (13 filings, 7 companies), 1% relative "
           "tolerance, qwen3:8b")
    return _save(fig, out_dir, "fig1_accuracy.png")


# --- figure 2 ------------------------------------------------------------------------------

def fig_tolerance(summary, out_dir):
    sens = summary["headline"]["sensitivity"]
    tols = sorted(sens, key=float)
    xs = [100 * float(t) for t in tols]
    series = [("A", BLUE, "A  Direct LLM"), ("B", ORANGE, "B  Extract + LLM math"),
              ("C", AQUA, "C  Extract + Python"), ("D", REFERENCE, "D  Oracle")]
    fig = plt.figure(figsize=(6.6, 3.3), dpi=DPI)
    ax = fig.add_axes([0.07, 0.15, 0.90, 0.62])
    ax.set_xscale("log")
    ax.set_xlim(0.03, 7.5)
    ax.set_ylim(0.74, 1.02)
    ax.axvline(1.0, color=MUTED, linewidth=0.7, zorder=1)
    ax.text(1.04, 0.745, "locked tolerance (1%)", fontsize=7.5, color=INK2, va="bottom", ha="left")
    for v, color, name in series:
        ys = [sens[t][v]["accuracy"] for t in tols]
        z = 2 if v == "D" else 3
        ax.plot(xs, ys, color=color, linewidth=2, solid_capstyle="round", solid_joinstyle="round", zorder=z,
                label=name)
        ax.scatter(xs, ys, s=(8 * PX * 72 / DPI) ** 2, color=color, edgecolors=SURFACE,
                   linewidths=2 * 72 / 96, zorder=z + 1)
    # Direct labels at the tightest tolerance, where the lines are apart.
    offsets = {"A": -0.004, "B": 0.004, "C": 0.0, "D": 0.0}
    for v, _, _ in series:
        y = sens[tols[0]][v]["accuracy"]
        ax.text(xs[0] / 1.15, y + offsets[v], f"{v}  {_pct(y)}", ha="right", va="center",
                fontsize=8, color=INK)
    ax.xaxis.set_major_locator(FixedLocator(xs))
    ax.xaxis.set_minor_locator(NullLocator())
    ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f"{x:g}%"))
    ax.yaxis.set_major_locator(FixedLocator([0.75, 0.8, 0.85, 0.9, 0.95, 1.0]))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda y, _: f"{100 * y:.0f}%"))
    ax.set_xlabel("Relative tolerance (log scale)")
    ax.spines["left"].set_visible(False)
    _grid(ax, "y")
    ax.legend(loc="lower right", bbox_to_anchor=(1.0, 0.04), fontsize=8)
    _title(fig, "Accuracy against the tolerance",
           "Tighter tolerances separate LLM arithmetic (A, B) from the Python calculator (C). C_tool equals C;\n"
           "A and B coincide from 0.5% up. Sensitivity analysis fixed in the metric rules; tests at 0.1% are "
           "exploratory.")
    return _save(fig, out_dir, "fig2_tolerance.png")


# --- figure 3 ------------------------------------------------------------------------------

def fig_errors(summary, out_dir):
    tax = summary["error_taxonomy"]
    versions = list(summary["headline"]["versions"])
    label_colors = [("concept_mapping", BLUE, "Concept mapping (wrong line item)"),
                    ("arithmetic", ORANGE, "Arithmetic (inputs right, calculation wrong)")]
    others = sorted({l for g in ("agent_failure", "hidden_error") for v in versions
                     for l in tax[g][v]["labels"]} - {l for l, _, _ in label_colors})
    if others:
        label_colors.append((others[0], AQUA, others[0].replace("_", " ").capitalize()))
    panels = [("agent_failure", "Final ratio wrong"), ("hidden_error", "Ratio within 1%, an input wrong")]
    xmax = max(1, max(tax[g][v]["cases"] for g, _ in panels for v in versions))
    fig = plt.figure(figsize=(6.6, 2.9), dpi=DPI)
    axes = [fig.add_axes([0.13, 0.24, 0.36, 0.52]), fig.add_axes([0.60, 0.24, 0.36, 0.52])]
    for ax, (group, name) in zip(axes, panels):
        ax.set_xlim(0, xmax + 0.9)
        ax.set_ylim(len(versions) - 0.5, -0.5)
        h = _bar_height(ax, len(versions))
        gap = _px_to_data(ax, 2)[0]
        for i, v in enumerate(versions):
            counts = tax[group][v]["labels"]
            parts = [(counts.get(l, 0), c) for l, c, _ in label_colors if counts.get(l, 0)]
            x = 0
            for j, (k, color) in enumerate(parts):
                start = x + (gap if j else 0)
                _hbar(ax, i, start, x + k, h, color, round_end=j == len(parts) - 1)
                x += k
            s = tax[group][v]
            ax.text(x + 0.08, i, f"{s['cases']}", va="center", ha="left", fontsize=8.5, color=INK)
        ax.set_yticks(range(len(versions)))
        ax.set_yticklabels(versions if ax is axes[0] else [""] * len(versions))
        ax.xaxis.set_major_locator(FixedLocator(range(0, xmax + 1)))
        ax.spines["left"].set_visible(False)
        _grid(ax, "x")
        ax.set_title(name, loc="left", fontsize=8.5, color=INK, pad=6, fontweight="semibold")
    axes[0].set_xlabel("Cases")
    axes[1].set_xlabel("Cases")
    fig.legend(handles=[Patch(color=c, label=n) for _, c, n in label_colors], loc="lower left",
               bbox_to_anchor=(0.10, 0.0), ncol=len(label_colors), fontsize=7.5)
    confirmed = sum(tax[g][v]["confirmed"] for g, _ in panels for v in versions)
    cases = sum(tax[g][v]["cases"] for g, _ in panels for v in versions)
    _title(fig, "Error cases by type",
           f"Labels confirmed by a reviewer: {confirmed}/{cases}. No localization, period, unit, formula or "
           "invented-number errors.")
    return _save(fig, out_dir, "fig3_errors.png")


# --- figure 4 ------------------------------------------------------------------------------

def _deviations(verification_rows, rules, version, split, repeat):
    out = []
    for r in verification_rows:
        if r["version"] != version or r["split"] != split or r["repeat_idx"] != repeat:
            continue
        fc = formula_check(r, rules)
        if fc.get("recomputed"):
            out.append((R.relative_error(r["predicted_ratio"], fc["recomputed"]), r))
    return out


def fig_arithmetic(summary, verification_rows, rules, out_dir):
    split, repeat = summary["split"], summary["repeat_idx"]
    rows = ["A", "B", "C"]
    names = {"A": "A  Direct LLM", "B": "B  Extract + LLM math", "C": "C  Extract + Python"}
    floor = 1e-7
    fig = plt.figure(figsize=(6.6, 3.0), dpi=DPI)
    ax = fig.add_axes([0.235, 0.19, 0.72, 0.50])
    ax.set_xscale("log")
    ax.set_xlim(floor / 1.6, 0.2)
    ax.set_ylim(len(rows) - 0.5, -0.5)
    for x, text in ((0.001, "0.1%"), (0.01, "1% tolerance")):
        ax.axvline(x, color=MUTED, linewidth=0.7, zorder=1)
        ax.text(x, 1.03, text, transform=ax.get_xaxis_transform(), fontsize=7.5, color=INK2,
                va="bottom", ha="center")
    rng = random.Random(7380)
    for i, v in enumerate(rows):
        devs = _deviations(verification_rows, rules, v, split, repeat)
        nonzero = [(d, r) for d, r in devs if d > 0]
        if not nonzero:
            ax.text(floor, i, f"all {len(devs)} answers: gap 0 (exact)", va="center", ha="left",
                    fontsize=8, color=INK2)
            continue
        xs = [max(d, floor) for d, _ in nonzero]
        ys = [i + rng.uniform(-0.22, 0.22) for _ in nonzero]
        ax.scatter(xs, ys, s=(8 * PX * 72 / DPI) ** 2, color=BLUE, edgecolors=SURFACE,
                   linewidths=2 * 72 / 96, zorder=3)
        worst_d, worst = max(nonzero, key=lambda t: t[0])
        if worst_d > 0.01:
            company, period = worst["filing_id"].split("_")[:2]
            short = {"gross_profit_margin": "gross margin", "current_ratio": "current ratio"}
            ax.annotate(f"{company} {period[:4]}\n{short.get(worst['ratio'], worst['ratio'].upper())}",
                        xy=(worst_d, ys[xs.index(max(xs))]), xytext=(0, -9),
                        textcoords="offset points", ha="center", va="top", fontsize=7, color=INK2,
                        linespacing=1.0)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([names[v] for v in rows])
    ticks = [1e-7, 1e-6, 1e-5, 1e-4, 1e-3, 1e-2, 1e-1]
    ax.xaxis.set_major_locator(FixedLocator(ticks))
    ax.xaxis.set_minor_locator(NullLocator())
    ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f"{100 * x:.5f}".rstrip("0").rstrip(".") + "%"))
    ax.set_xlabel("Gap between the answer and its own inputs through the defined formula (relative, log scale)")
    ax.spines["left"].set_visible(False)
    _grid(ax, "x")
    sec = {v: summary["headline"]["versions"][v]["secondary"] for v in rows}
    over = {v: sec[v]["own_input_deviation_over_0.1pct"] for v in rows}
    beyond_all = all(sec[v]["own_input_deviation_over_0.1pct_beyond_rounding"] == over[v] for v in rows)
    arith = {v: sec[v]["formula_checks"].get("arithmetic", 0) for v in rows}
    _title(fig, "Arithmetic precision: answer vs the version's own inputs",
           f"52 answers per version; 0 means exact. Inside the 1% tolerance, gaps above 0.1%: "
           f"A {over['A']}, B {over['B']}, C {over['C']}"
           + (",\nnone explained by rounding." if beyond_all else ".\n")
           + f" Arithmetic errors beyond 1%: A {arith['A']}, B {arith['B']}, C {arith['C']}.")
    return _save(fig, out_dir, "fig4_arithmetic.png")


# --- entry point ----------------------------------------------------------------------------

def make_all(run_dir: Path, out_dir: Path = None) -> list:
    rules = R.load_rules()
    eval_dir = run_dir / "eval"
    if not (eval_dir / "summary.json").exists() or not (eval_dir / "verification.jsonl").exists():
        from eval.run import main as run_eval
        run_eval(["--run-id", run_dir.name, "--results-dir", str(run_dir.parent), "--quiet"])
    summary = json.loads((eval_dir / "summary.json").read_text(encoding="utf-8"))
    verification = [json.loads(l) for l in (eval_dir / "verification.jsonl").read_text(encoding="utf-8").splitlines()
                    if l.strip()]
    out_dir = out_dir or eval_dir / "figures"
    out_dir.mkdir(parents=True, exist_ok=True)
    _style()
    return [fig_accuracy(summary, out_dir), fig_tolerance(summary, out_dir), fig_errors(summary, out_dir),
            fig_arithmetic(summary, verification, rules, out_dir)]


def main(argv=None) -> int:
    rules = R.load_rules()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run-id", default=rules.raw["headline"]["run_id"])
    parser.add_argument("--results-dir", default=str(ROOT / "results"))
    args = parser.parse_args(argv)
    for path in make_all(Path(args.results_dir) / args.run_id):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
