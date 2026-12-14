"""The label guide.

Usage:
  python -m pipeline.guide
"""

from __future__ import annotations

import argparse
import re
from typing import Any

from pipeline.common import ANNOTATION, CORPUS, md_table, read_jsonl, write_text
from pipeline.labels import TOPICS

GUIDE_V1 = ANNOTATION / "guide_v1.md"

TOPIC_EXAMPLES = {
    "numbers_sets_logic": "ubb-math-2022-055",
    "functions_basic": "utcn-math-2025-103",
    "equations_inequalities": "ubb-math-2026-883",
    "sequences_progressions": "ubb-math-2026-816",
    "combinatorics_probability": "uaic-math-2025-004",
    "complex_numbers": "unibuc-math-2017-057",
    "polynomials": "unibuc-math-2019-039",
    "matrices_determinants_systems": "unibuc-math-2017-027",
    "algebraic_structures": "ubb-math-2026-835",
    "limits_continuity": "unibuc-math-2015-051",
    "derivatives": "utcn-math-2025-404",
    "integrals": "utcn-math-2025-907",
    "trigonometry": "ubb-math-2026-602",
    "geometry_analytic": "ubb-math-2026-1177",
    "geometry_synthetic": "unibuc-math-2015-056",
    "math_other": "ase-math-2025-084",
    "cs_basics": "ubb-programming-2026-011",
    "cs_number_algorithms": "ubb-programming-2026-678",
    "cs_arrays_sorting": "ubb-programming-2026-456",
    "cs_matrices": "unibuc-programming-2016-008",
    "cs_strings": "unibuc-programming-2016-012",
    "cs_recursion": "ubb-programming-2026-832",
    "cs_backtracking": "ubb-programming-2026-867",
    "cs_dynamic_programming": "ubb-programming-2026-735",
    "cs_graphs_trees": "unibuc-programming-2018-027",
    "cs_data_structures": "unibuc-programming-2017-011",
    "cs_other": "ubb-programming-2026-037",
}
# (subject, level, id, why)
DIFFICULTY_EXAMPLES = [
    ("math", 1, "utcn-math-2025-177", "a 2×2 determinant: one formula"),
    ("math", 1, "uaic-math-2019-001", "the middle-term property of a progression, then a linear equation"),
    ("math", 2, "ubb-math-2025-015", "two formulas of a progression, then a linear system"),
    ("math", 2, "utcn-math-2025-404", "derivative of a product, then a condition on the discriminant"),
    ("math", 3, "ubb-math-2026-070", "needs the idea to multiply one equation by z and subtract the other"),
    ("math", 3, "ubb-math-2026-1241", "needs the substitution x → e − x and adding the two forms of the integral"),
    ("informatics", 1, "unibuc-programming-2015-043", "evaluates one expression"),
    ("informatics", 1, "ubb-programming-2026-011", "reads one logical condition"),
    ("informatics", 2, "ubb-programming-2026-464", "traces a recursive call and tests divisibility for each option"),
    ("informatics", 2, "unibuc-programming-2016-012", "traces a loop that changes the string it walks through"),
    ("informatics", 3, "unibuc-programming-2019-057", "counts arrangements by cases on the number of vowels"),
    ("informatics", 3, "unibuc-programming-2023-056", "turns common divisors into connected components, with cases for the primes"),
]


def example_ids() -> set[str]:
    return {*TOPIC_EXAMPLES.values(), *(e[2] for e in DIFFICULTY_EXAMPLES)}


def excerpt(item: dict[str, Any], length: int) -> str:
    text = re.sub(r"\s+", " ", item["text"]).strip()
    return text if len(text) <= length else text[:length].rsplit(" ", 1)[0] + " …"


def guide() -> str:
    corpus = {c["id"]: c for c in read_jsonl(CORPUS)}
    missing = sorted(example_ids() - corpus.keys())
    if missing:
        raise SystemExit(f"guide examples that are not in the corpus: {missing}")
    parts = [
        "# Label guide v1",
        "Every exercise gets one **topic**, one **item type** and one **difficulty**. Read the whole exercise, with its "
        "answer options, and solve it at least in outline before choosing. Examples are quoted from the corpus as "
        "extracted, so some formulas are flattened.",
        "## Topic",
        "Choose exactly one topic, from the list of the exercise's subject.\n\n"
        "**Tie rule:** the topic of the technique needed in the decisive step. If still tied, the topic listed first in the table.",
    ]
    for subject, topics in TOPICS.items():
        rows = []
        for code, covers in topics.items():
            item = corpus[TOPIC_EXAMPLES[code]]
            if item["subject"] != subject:
                raise SystemExit(f"{item['id']} is not a {subject} item")
            rows.append((f"`{code}`", covers, f"{excerpt(item, 90)} ({item['id']})"))
        parts += [f"### {subject}", md_table(["Topic", "Covers", "Example"], rows)]
    parts += [
        "## Item type",
        "Apply the rules in order; the first that matches wins.\n\n"
        "1. `program`: any part asks to write a program, subprogram or pseudocode.\n"
        "2. `multiple_choice`: answer options are given. Choosing a piece of code from a list is not writing it.\n"
        '3. `proof`: every part asks to prove or show ("arătați că", "demonstrați").\n'
        "4. `problem`: everything else.",
        "## Difficulty",
        "| Level | Rule |\n|---|---|\n"
        "| 1 | Direct application of one formula or standard procedure, at most 2 steps |\n"
        "| 2 | Several standard steps, or two concepts combined |\n"
        "| 3 | Needs a non-standard idea, case analysis, or a multi-concept proof |\n\n"
        "An exercise with sub-parts gets the level of its hardest part.",
        md_table(
            ["Subject", "Level", "Example", "Why"],
            [(s, level, f"{excerpt(corpus[i], 80)} ({i})", why) for s, level, i, why in DIFFICULTY_EXAMPLES],
        ),
        "## Damaged exercises",
        "If the extraction damaged the text, label the exercise that was meant, as far as it can be recognised. If the "
        "subject itself is wrong, choose `math_other` or `cs_other`.",
    ]
    return "\n\n".join(parts) + "\n"


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    write_text(GUIDE_V1, guide())
    print(GUIDE_V1)


if __name__ == "__main__":
    main()
