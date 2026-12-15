"""T3.5: are the correct answers spread evenly over the letters? Needs no labels.

Usage: python -m analysis.answer_letters
"""

from __future__ import annotations

from collections import Counter, defaultdict

import matplotlib.pyplot as plt
import numpy as np
from scipy.stats import chisquare

from analysis.common import BLUE, GRID, MIN_GROUP, MUTED, exams, parse, save, section
from pipeline.common import CORPUS, SEED, md_table, read_jsonl, update_numbers

SIMULATIONS = 100_000


def uniform_test(observed: list[int]) -> tuple[str, float]:
    n, k = sum(observed), len(observed)
    if n / k >= 5:
        return "chi-square", float(chisquare(observed).pvalue)
    rng = np.random.default_rng(SEED)
    draws = rng.multinomial(n, [1 / k] * k, size=SIMULATIONS)
    statistic = ((draws - n / k) ** 2).sum(axis=1)
    return "Monte-Carlo", float((1 + (statistic >= sum((o - n / k) ** 2 for o in observed) - 1e-9).sum()) / (SIMULATIONS + 1))


def main() -> None:
    parse(__doc__)
    groups: dict[int, Counter] = defaultdict(Counter)
    skipped = 0
    universities: Counter = Counter()
    corpus = read_jsonl(CORPUS)
    in_collections = sum(bool(c["has_options"] and c["answer"]) for c in corpus) - sum(bool(c["has_options"] and c["answer"]) for c in exams(corpus))
    for c in exams(corpus):
        if not c["has_options"] or not c["answer"]:
            continue
        k = len(c["options"])
        if c["answer"] not in "ABCDEFGH"[:k]:
            skipped += 1
            continue
        groups[k][c["answer"]] += 1
        universities[c["university"]] += 1
    rows, numbers, plotted = [], {}, []
    for k in sorted(groups):
        observed = [groups[k][letter] for letter in "ABCDEFGH"[:k]]
        test, p = uniform_test(observed)
        rows.append((k, sum(observed), ", ".join(f"{letter}: {o}" for letter, o in zip("ABCDEFGH", observed)), test, f"{p:.3g}"))
        numbers[str(k)] = {"n": sum(observed), "observed": observed, "test": test, "p": round(p, 4)}
        if sum(observed) >= MIN_GROUP:
            plotted.append((k, observed))

    fig, axes = plt.subplots(1, len(plotted), figsize=(4.2 * len(plotted), 2.6), squeeze=False)
    for ax, (k, observed) in zip(axes.flat, plotted):
        bars = ax.bar(list("ABCDEFGH"[:k]), observed, width=0.55, color=BLUE)
        ax.bar_label(bars, fontsize=8, label_type="center", color="white")
        ax.axhline(sum(observed) / k, color=MUTED, linewidth=1, linestyle="--")
        ax.text(k - 0.6, sum(observed) / k, " uniform", fontsize=8, color=MUTED, va="center")
        ax.set_yticks([])
        ax.spines["left"].set_visible(False)
        ax.spines["bottom"].set_color(GRID)
        ax.tick_params(length=0)
        ax.margins(y=0.15)
        ax.set_title(f"Correct answers, questions with {k} options (n={sum(observed)})")
    save(fig, "answer_letters.png")
    update_numbers(answer_distribution=numbers)
    section(
        "T3.5",
        "\n\n".join(
            [
                "## Position of the correct answer (T3.5)",
                "![Correct answers per letter](figures/answer_letters.png)\n\n*No labels are used, so the LLM error rate does not apply.*",
                md_table(["Options", "n", "Observed", "Test against uniform", "p"], rows),
                f"Exercises with options and a known single correct letter: {', '.join(f'{u} {n}' for u, n in universities.most_common())}."
                + f" Only exams; the collections of practice questions hold {in_collections} such exercises."
                + (f" Left out, answer outside the detected options: {skipped}." if skipped else "")
                + (f" Groups with n < {MIN_GROUP} are not plotted." if len(plotted) < len(groups) else ""),
            ]
        ),
    )


if __name__ == "__main__":
    main()
