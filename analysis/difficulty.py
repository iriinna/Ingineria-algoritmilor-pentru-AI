"""T3.2: mean difficulty per university and year.

Usage: python -m analysis.difficulty
"""

from __future__ import annotations

import math
from typing import Any

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import MaxNLocator
from scipy.stats import spearmanr

from analysis.common import BLUE, GRID, MIN_GROUP, MUTED, label_note, exams, labelled, parse, save, section
from pipeline.collection_list import collections
from pipeline.common import SEED, md_table


def bootstrap_mean(values: list[int], resamples: int = 1000) -> tuple[float, float]:
    rng = np.random.default_rng(SEED)
    data = np.asarray(values)
    means = data[rng.integers(0, len(data), (resamples, len(data)))].mean(axis=1)
    return tuple(float(x) for x in np.percentile(means, [2.5, 97.5]))


def trends(rows: list[dict[str, Any]]) -> dict[str, tuple[int, float, float] | None]:
    """Per university (n, Spearman rho, p) between year and difficulty; None when either is constant."""
    out: dict[str, tuple[int, float, float] | None] = {}
    for u in sorted({r["university"] for r in rows}):
        part = [(r["year"], r["difficulty"]) for r in rows if r["university"] == u and r["year"]]
        years, levels = zip(*part) if part else ((), ())
        if len(set(years)) < 2 or len(set(levels)) < 2:
            out[u] = None
            continue
        rho, p = spearmanr(years, levels)
        out[u] = None if math.isnan(rho) else (len(part), float(rho), float(p))
    return out


def main() -> None:
    parse(__doc__)
    everything = labelled()
    rows = exams(everything)
    practice = [r for r in everything if r["doc_file"] in collections()]
    groups: dict[tuple[str, int], list[int]] = {}
    for r in rows:
        if r["year"]:
            groups.setdefault((r["university"], r["year"]), []).append(r["difficulty"])
    points = {k: (len(v), float(np.mean(v)), *bootstrap_mean(v)) for k, v in sorted(groups.items())}
    plotted = {k: v for k, v in points.items() if v[0] >= MIN_GROUP}
    small = [f"{u} {y} (n={v[0]})" for (u, y), v in points.items() if v[0] < MIN_GROUP]
    shown = sorted({u for u, _ in plotted})

    cols = min(3, len(shown))
    lines = math.ceil(len(shown) / cols)
    years = [y for _, y in plotted]
    fig, axes = plt.subplots(lines, cols, figsize=(3.6 * cols, 2.6 * lines), sharex=True, sharey=True, squeeze=False)
    for ax in axes.flat[len(shown) :]:
        ax.set_visible(False)
    for ax, u in zip(axes.flat, shown):
        series = [(y, *v) for (name, y), v in plotted.items() if name == u]
        x = [s[0] for s in series]
        ax.vlines(x, [s[3] for s in series], [s[4] for s in series], color=BLUE, linewidth=1.5, alpha=0.5)
        ax.plot(x, [s[2] for s in series], color=BLUE, linewidth=2, marker="o", markersize=6, markeredgecolor="white")
        for s in series:
            ax.annotate(f"{s[1]}", (s[0], 0.6), ha="center", fontsize=6.5, color=MUTED, rotation=90 if len(series) > 4 else 0)
        ax.set_title(u)
        ax.set_ylim(0.55, 3.05)
        ax.set_xlim(min(years) - 1, max(years) + 1)
        ax.set_yticks([1, 2, 3])
        ax.xaxis.set_major_locator(MaxNLocator(5, integer=True))
        ax.tick_params(labelbottom=True, length=0)
        ax.grid(axis="y", color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
    fig.suptitle("Mean difficulty (1–3) per year, with 95% bootstrap intervals; n above the axis", x=0.02, ha="left", fontsize=10)
    fig.tight_layout()
    save(fig, "difficulty_by_year.png")

    trend = trends(rows)
    section(
        "T3.2",
        "\n\n".join(
            [
                "## Difficulty over time (T3.2)",
                f"![Mean difficulty per year](figures/difficulty_by_year.png)\n\n*Only university-years with at least {MIN_GROUP} exercises. {label_note('difficulty')}*",
                md_table(
                    ["University", "Items with a year", "Spearman ρ (year, difficulty)", "p"],
                    [(u, t[0], f"{t[1]:+.3f}", f"{t[2]:.3g}") if t else (u, "", "not defined (one year or one level)", "") for u, t in trend.items()],
                ),
                f"Not plotted (n < {MIN_GROUP}): {', '.join(small) or 'none'}.",
                "Collections of practice questions, left out above: "
                + (
                    "; ".join(
                        f"{u} n={len(v)}, mean difficulty {np.mean(v):.2f}"
                        for u in sorted({r["university"] for r in practice})
                        for v in [[r["difficulty"] for r in practice if r["university"] == u]]
                    )
                    or "none"
                )
                + ".",
                "Exercises of one exam are not independent, so the p-values are optimistic. A university's exam format also changes "
                "over the years (open problems, then multiple choice), which the trend does not separate from difficulty.",
            ]
        ),
    )


if __name__ == "__main__":
    main()
