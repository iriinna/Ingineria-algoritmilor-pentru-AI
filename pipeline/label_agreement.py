"""P5.3: are the automatic labels stable? A sample is labelled a second time, at another effort and in other
groups, and the two sets of labels are compared. This is not an error rate: both runs can be wrong together.

Usage: python -m pipeline.label_agreement        # run again to resume
Output: reports/label_agreement.md
"""

from __future__ import annotations

import argparse
from collections import Counter
from typing import Any

from sklearn.metrics import cohen_kappa_score

from pipeline.common import CORPUS, REPORTS, fmt_rate, md_table, rate, read_jsonl, stratified_sample, update_numbers, write_text
from pipeline.guide import example_ids
from pipeline.llm import RUNS, connect, run
from pipeline.llm_annotate import FIELDS, PER_CALL, llm_labels, problem, requests_for

TOTAL, EFFORT = 300, "medium"


def compare(first: dict[str, dict[str, Any]], second: dict[str, dict[str, Any]], field: str) -> tuple[dict[str, Any], float]:
    """Share of equal labels, and Cohen's kappa (with quadratic weights for the difficulty)."""
    a, b = [first[i][field] for i in second], [second[i][field] for i in second]
    kappa = cohen_kappa_score(a, b, weights="quadratic" if field == "difficulty" else None)
    return rate(sum(x == y for x, y in zip(a, b)), len(a)), round(float(kappa), 3)


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    labels = llm_labels()
    # The guide gives the answer for its own examples, so they are left out.
    items = stratified_sample([c for c in read_jsonl(CORPUS) if c["id"] not in example_ids() and labels[c["id"]]["topic"]], TOTAL)
    subject = {i["id"]: i["subject"] for i in items}
    again, failures = run(connect(), requests_for(items, EFFORT), lambda i, v: problem(subject[i], v), RUNS / "agreement.jsonl", PER_CALL)
    results = {f: compare(labels, again, f) for f in FIELDS}
    confused = Counter(tuple(sorted((labels[i]["topic"], again[i]["topic"]))) for i in again if labels[i]["topic"] != again[i]["topic"])
    write_text(
        REPORTS / "label_agreement.md",
        f"# Stability of the automatic labels\n\n{len(again)} exercises, stratified by university (seed 42), were labelled a second time by the same "
        f"language model, at `{EFFORT}` instead of `low` effort. No person checked the labels. The agreement shows how stable they are, "
        "**not how correct**: both runs can make the same mistake.\n\n"
        + md_table(["Field", "Same label", "Cohen's kappa"], [(f, fmt_rate(r), k) for f, (r, k) in results.items()])
        + "\n\nThe kappa of the difficulty has quadratic weights."
        + (f" Without a valid second label: {len(failures)}." if failures else "")
        + "\n\n## Topics that change most often\n\n"
        + md_table(["Topics", "Exercises"], [(" / ".join(pair), n) for pair, n in confused.most_common(10)]),
    )
    update_numbers(**{f"label_agreement_{f}": r for f, (r, _) in results.items()}, **{f"label_kappa_{f}": k for f, (_, k) in results.items()})
    print((REPORTS / "label_agreement.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
