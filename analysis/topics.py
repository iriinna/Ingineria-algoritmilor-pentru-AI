"""T3.1: share of each topic within each university, in the exams; the collections are counted apart.

Usage: python -m analysis.topics
"""

from __future__ import annotations

from collections import Counter
from typing import Any

import matplotlib.pyplot as plt

from analysis.common import MIN_GROUP, label_note, exams, heatmap, labelled, parse, save, section
from pipeline.collection_list import collections
from pipeline.common import md_table
from pipeline.labels import TOPICS


def counts(rows: list[dict[str, Any]], subject: str) -> dict[str, Counter]:
    out: dict[str, Counter] = {}
    for r in rows:
        if r["subject"] == subject:
            out.setdefault(r["university"], Counter())[r["topic"]] += 1
    return dict(sorted(out.items()))


def top3(counter: Counter) -> set[str]:
    return {t for t, _ in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:3]}


def main() -> None:
    parse(__doc__)
    everything = labelled()
    rows = exams(everything)
    practice = [r for r in everything if r["doc_file"] in collections()]
    parts = ["## Topic frequency (T3.1)"]
    for subject, topics in TOPICS.items():
        table = counts(rows, subject)
        shown = [u for u, c in table.items() if c.total() >= MIN_GROUP]
        small = [f"{u} (n={c.total()})" for u, c in table.items() if c.total() < MIN_GROUP]
        shares = [[100 * table[u][t] / table[u].total() for u in shown] for t in topics]
        fig, ax = plt.subplots(figsize=(1.6 + 1.1 * len(shown), 0.9 + 0.32 * len(topics)))
        heatmap(
            ax, shares, list(topics), [f"{u}\nn={table[u].total()}" for u in shown], lambda v: f"{v:.0f}" if v >= 0.5 else "·", max(map(max, shares))
        )
        ax.set_title(f"Topics in {subject}: % of each university's exercises")
        name = f"topics_{subject}.png"
        save(fig, name)
        total = sum(table.values(), Counter())
        other = [t for t in topics if t.endswith("_other")][0]
        parts += [
            f"### {subject}",
            f"![Topics per university](figures/{name})\n\n*Share of each topic (%) among the {subject} exam exercises of each university. {label_note('topic')}*",
            md_table(["Topic", *table, "All"], [(t, *(table[u][t] for u in table), total[t]) for t in topics]),
            f"`{other}` holds {total[other] / total.total():.1%} of the exercises (the plan asks for less than 5%)."
            + (f" Not plotted (n < {MIN_GROUP}): {', '.join(small)}." if small else ""),
        ]
        held = counts(practice, subject)
        if held:
            parts += [
                f"Collections of practice questions, {subject} (not in the figure or in the shares):",
                md_table(["Topic", *held], [(t, *(held[u][t] for u in held)) for t in topics]),
            ]
    section("T3.1", "\n\n".join(parts))


if __name__ == "__main__":
    main()
