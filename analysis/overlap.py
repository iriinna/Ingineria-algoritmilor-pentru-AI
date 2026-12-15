"""T3.3: exercises that repeat within and between universities. Needs no labels.

Usage: python -m analysis.overlap
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

import matplotlib.pyplot as plt

from analysis.common import heatmap, parse, save, section
from pipeline.common import CORPUS, DUP_MEMBERS, md_table, read_jsonl, update_numbers


def main() -> None:
    parse(__doc__)
    corpus = read_jsonl(CORPUS)
    members = defaultdict(list)
    for item in [*corpus, *read_jsonl(DUP_MEMBERS)]:
        if item["near_dup_group"]:
            members[item["near_dup_group"]].append(item)
    universities = sorted({c["university"] for c in corpus})
    groups = {c["near_dup_group"]: c for c in reversed(corpus) if c["near_dup_group"]}
    pairs: Counter = Counter()
    for item in groups.values():
        present = item["group_universities"]
        for a in present:
            for b in present:
                if a != b or len(present) == 1:
                    pairs[a, b] += 1
    matrix = [[pairs[a, b] for b in universities] for a in universities]
    n = Counter(c["university"] for c in corpus)

    fig, ax = plt.subplots(figsize=(1.4 + 0.85 * len(universities), 0.9 + 0.5 * len(universities)))
    heatmap(ax, matrix, [f"{u} (n={n[u]})" for u in universities], universities, str, max(map(max, matrix)))
    ax.set_title(f"Groups of repeated exercises shared by two universities ({len(groups)} groups)")
    save(fig, "overlap.png")

    top = sorted(groups.values(), key=lambda c: (-c["group_size"], c["id"]))[:20]
    shared = sum(len(c["group_universities"]) > 1 for c in groups.values())
    update_numbers(near_dup_groups=len(groups), near_dup_groups_across_universities=shared)
    section(
        "T3.3",
        "\n\n".join(
            [
                "## Repeated exercises (T3.3)",
                f"{len(groups)} groups of near-duplicates (similarity ≥ 0.85), of which {shared} reach more than one university. "
                "**Limitation:** this is a lower bound. Formulas come out of two PDFs of one exercise in a different order, so some reprints, "
                "mostly UBB exams in the 2026 collections, stay below 0.85.",
                "![Overlap between universities](figures/overlap.png)\n\n*Off the diagonal: groups with members in both universities. "
                "On the diagonal: groups inside one university only. No labels are used, so the LLM error rate does not apply.*",
                md_table(["University", *universities], [(u, *row) for u, row in zip(universities, matrix)]),
                "### The 20 largest groups\n\nMost repeats inside UniBuc are the same question in the variants "
                "of one exam. The size counts every copy; an exercise transcribed by hand and the copy read from the PDF are two copies from one file.",
                md_table(
                    ["Size", "Files", "Universities", "Years", "Kept exercise", "Text"],
                    [
                        (
                            c["group_size"],
                            len({m["doc_file"] for m in members[c["near_dup_group"]]}),
                            ", ".join(c["group_universities"]),
                            ", ".join(map(str, sorted({m["year"] for m in members[c["near_dup_group"]] if m["year"]}))),
                            c["id"],
                            re.sub(r"\s+", " ", c["text"]).strip()[:150],
                        )
                        for c in top
                    ],
                ),
            ]
        ),
    )


if __name__ == "__main__":
    main()
