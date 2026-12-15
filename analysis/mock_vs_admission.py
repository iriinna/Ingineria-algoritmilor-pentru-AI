"""T3.4: real exams compared with mock exams, only inside one university and without the collections.

Usage: python -m analysis.mock_vs_admission
"""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

import numpy as np
from scipy.stats import chi2_contingency, mannwhitneyu

from analysis.common import label_note, labelled, parse, section
from pipeline.common import md_table, update_numbers
from pipeline.labels import TOPICS

TYPES = ("admission", "mock")
MIN_EACH = 30


def by_type(rows: list[dict[str, Any]], field: str) -> dict[str, list[Any]]:
    return {t: [r[field] for r in rows if r["exam_type"] == t] for t in TYPES}


def comparable(rows: list[dict[str, Any]]) -> list[str]:
    """The universities with enough exercises of both kinds."""
    counts = Counter((r["university"], r["exam_type"]) for r in rows)
    return sorted(u for u in {r["university"] for r in rows} if all(counts[u, t] >= MIN_EACH for t in TYPES))


def direction(rows: list[dict[str, Any]], university: str) -> int:
    """+1 when the mock exams are harder on average, -1 when easier."""
    levels = by_type([r for r in rows if r["university"] == university], "difficulty")
    if not all(levels.values()):
        return 0
    return int(np.sign(np.mean(levels["mock"]) - np.mean(levels["admission"])))


def topic_test(rows: list[dict[str, Any]], subject: str) -> tuple[float, int, float, float, float] | None:
    """chi2, degrees of freedom, p, Cramér's V, share of cells with an expected count below 5."""
    counts = {t: Counter(v) for t, v in by_type([r for r in rows if r["subject"] == subject], "topic").items()}
    topics = [t for t in TOPICS[subject] if any(c[t] for c in counts.values())]
    table = np.array([[c[t] for t in topics] for c in counts.values()])
    if len(topics) < 2 or not table.sum(axis=1).all():
        return None
    chi2, p, dof, expected = chi2_contingency(table)
    return float(chi2), int(dof), float(p), math.sqrt(chi2 / (table.sum() * min(len(topics) - 1, 1))), float((expected < 5).mean())


def main() -> None:
    parse(__doc__)
    rows = labelled(exams_only=True)
    counts = Counter((r["university"], r["exam_type"]) for r in rows)
    universities = sorted({r["university"] for r in rows})
    means = {
        (u, t): f"{np.mean([r['difficulty'] for r in rows if (r['university'], r['exam_type']) == (u, t)]):.2f}" if counts[u, t] else "" for u in universities for t in TYPES
    }
    tested = comparable(rows)
    parts = [
        "## Real exams and mock exams (T3.4)",
        f"The comparison is made only inside one university, where it has at least {MIN_EACH} exercises of each kind: between universities it "
        "would mix the kind of exam with the university. The collections of practice questions are left out.",
        md_table(
            ["University", "admission", "mock", "Mean difficulty, admission", "Mean difficulty, mock"],
            [(u, counts[u, "admission"], counts[u, "mock"], means[u, "admission"], means[u, "mock"]) for u in universities],
        ),
        f"*{label_note('topic', 'difficulty')}*",
    ]
    if not tested:
        parts.append(f"**No university has {MIN_EACH} exercises of each kind, so no test was made**: the numbers above only describe the data.")
    for u in tested:
        mine = [r for r in rows if r["university"] == u]
        levels = by_type(mine, "difficulty")
        statistic, p = mannwhitneyu(levels["mock"], levels["admission"])
        effect = 2 * statistic / (len(levels["mock"]) * len(levels["admission"])) - 1
        parts += [
            f"### {u}",
            f"Mann-Whitney U = {statistic:.0f}, p = {p:.3g}, rank-biserial correlation {effect:+.3f} (positive when mock exercises are harder).",
            md_table(
                ["Subject", "χ² of the topics", "df", "p", "Cramér's V", "Cells with expected count < 5"],
                [(s, f"{t[0]:.1f}", t[1], f"{t[2]:.3g}", f"{t[3]:.3f}", f"{t[4]:.0%}") for s in TOPICS if (t := topic_test(mine, s))],
            ),
        ]
    update_numbers(mock_comparable_universities=tested)
    section("T3.4", "\n\n".join(parts))


if __name__ == "__main__":
    main()
