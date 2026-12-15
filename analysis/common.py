"""Shared by the Phase 3 scripts: labelled data, figure style, sections of reports/stats.md."""

from __future__ import annotations

import argparse
import json
import re
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap

from pipeline.collection_list import collections
from pipeline.common import ANNOTATED, FIGURES, NUMBERS, REPORTS, fmt_rate, read_jsonl, set_seed, write_text

STATS = REPORTS / "stats.md"
MIN_GROUP = 20  # smaller groups are listed, not plotted
INK, MUTED, GRID, BLUE = "#191919", "#666666", "#e4e4e4", "#257de0"
BLUES = LinearSegmentedColormap.from_list("blues", ["#ffffff", "#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"])

plt.rcParams.update(
    {
        "font.size": 9,
        "text.color": INK,
        "axes.labelcolor": MUTED,
        "axes.edgecolor": GRID,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.titlesize": 10,
        "axes.titleweight": "bold",
        "axes.titlelocation": "left",
    }
)


def parse(doc: str | None) -> None:
    argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    set_seed()


def exams(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Without the collections of practice questions, which say nothing about what exams ask."""
    left_out = collections()
    return [r for r in rows if r["doc_file"] not in left_out]


def labelled(exams_only: bool = False) -> list[dict[str, Any]]:
    if not ANNOTATED.exists():
        raise SystemExit(f"{ANNOTATED} does not exist: run python -m pipeline.annotate first (P7.1)")
    rows = [r for r in read_jsonl(ANNOTATED) if r["topic"]]
    return exams(rows) if exams_only else rows


def label_note(*fields: str) -> str:
    """The caption that every figure made from labels must carry."""
    numbers = json.loads(NUMBERS.read_text(encoding="utf-8"))
    note = "Automatic labels, not checked by hand"
    partial = [f"{fmt_rate(r)} of the {s} exercises" for s, r in numbers["llm_labelled_by_subject"].items() if r["k"] < r["n"]]
    if partial:
        note += f"; labelled so far: {', '.join(partial)}"
    rates = [f"{f} {fmt_rate(numbers[f'label_agreement_{f}'])}" for f in fields if f"label_agreement_{f}" in numbers]
    return note + (". Agreement between two labelling runs: " + "; ".join(rates) if rates else ". Their stability was not measured") + "."


def save(fig: Any, name: str) -> None:
    FIGURES.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURES / name, dpi=170, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def heatmap(ax: Any, values: Any, rows: list[str], cols: list[str], fmt: Any, vmax: float) -> None:
    ax.imshow(values, cmap=BLUES, vmin=0, vmax=vmax, aspect="auto")
    ax.set_xticks(range(len(cols)), cols)
    ax.set_yticks(range(len(rows)), rows)
    ax.tick_params(length=0)
    ax.spines[:].set_visible(False)
    # White gaps between the cells.
    ax.set_xticks([x - 0.5 for x in range(1, len(cols))], minor=True)
    ax.set_yticks([y - 0.5 for y in range(1, len(rows))], minor=True)
    ax.grid(which="minor", color="white", linewidth=2)
    ax.tick_params(which="minor", length=0)
    for y in range(len(rows)):
        for x in range(len(cols)):
            ax.text(x, y, fmt(values[y][x]), ha="center", va="center", fontsize=8, color="white" if values[y][x] > 0.55 * vmax else INK)


def section(task: str, text: str) -> None:
    """Replace the section of one task in reports/stats.md, keeping the others, in task order."""
    old = STATS.read_text(encoding="utf-8") if STATS.exists() else ""
    parts = dict(re.findall(r"<!-- (T3\.\d) -->\n(.*?)(?=\n<!-- T3|\Z)", old, flags=re.S))
    parts[task] = text.strip() + "\n"
    write_text(STATS, "# Statistics\n\n" + "\n".join(f"<!-- {k} -->\n{parts[k].strip()}\n" for k in sorted(parts)))
    print(text)
