"""T0.3: answers and solutions linked to corpus items, and the papers where the counts differ.

The parsing and the linking by (year, subject, variant, printed exercise number) are done by
`python -m examcrawler build-dataset` (examcrawler/dataset/solutions.py); this step reads them.

Usage: python -m pipeline.answers        # print 10 random linked answers to check against the PDFs
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from collections import defaultdict
from typing import Any

from pipeline.common import ANSWERS, CONFIG, CORPUS, CRAWLER, REPORTS, SEED, md_table, read_jsonl, write_text

CHECK = CRAWLER / "reports" / "answer_check.json"


def answer_rows(corpus: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "id": item["id"],
            "answer": item["answer"],
            "solution": item["solution"],
            "answer_source_file": item["_answer_source"].removeprefix("data/raw/"),
        }
        for item in corpus
        if item["extraction"] != "manual" and (item["answer"] or item["solution"]) and item["_answer_source"]
    ]


def write_mismatches() -> int:
    """reports/answer_mismatch.csv (papers with different counts) and reports/answers.md (all papers)."""
    check = json.loads(CHECK.read_text(encoding="utf-8"))
    numbers: dict[str, list[str]] = defaultdict(list)
    for m in check["mismatches"]:
        if m["type"] in ("question_missing", "answer_missing") and m.get("number"):
            numbers[m["exam"]].append(str(m["number"]))
    papers = [p for p in check["papers"] if p["subject"] != "physics"]
    rows = []
    for p in papers:
        if p["questions_in_exam"] != p["answers_in_sheet"]:
            missing = "all (no answer sheet)" if not p["answers_in_sheet"] else "; ".join(numbers[p["exam"]])
            rows.append([p["exam"].removeprefix("data/raw/"), p["questions_in_exam"], p["answers_in_sheet"], missing])
    REPORTS.mkdir(parents=True, exist_ok=True)
    with (REPORTS / "answer_mismatch.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(["doc", "n_items", "n_answers", "missing"])
        writer.writerows(rows)
    other = [m for m in check["mismatches"] if m["type"] in ("answer_conflict", "statement_differs") and "/physics/" not in m["exam"]]
    decided = []
    for path, column in ((CONFIG / "answer_overrides.csv", "answer"), (CONFIG / "solution_overrides.csv", "solution_of")):
        with path.open(encoding="utf-8", newline="") as fh:
            decided += [(r["id"], column, r[column], r["reason"]) for r in csv.DictReader(fh)]
    write_text(
        REPORTS / "answers.md",
        f"# Exam papers checked against their answer sheets\n\n{len(papers)} papers, {len(rows)} with different counts "
        "(`reports/answer_mismatch.csv`). Physics papers are left out.\n\n"
        + md_table(
            ["Paper", "Questions", "Answers", "Status"],
            [(p["exam"].removeprefix("data/raw/"), p["questions_in_exam"], p["answers_in_sheet"], p["status"]) for p in papers],
        )
        + "\n\n## Disagreements between sources\n\n"
        + md_table(["Paper", "Type", "Detail"], [(m["exam"].removeprefix("data/raw/"), m["type"], m["detail"]) for m in other])
        + "\n\n## Decided case by case\n\n"
        + md_table(["Item", "Field", "Value", "Reason"], decided),
    )
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-n", type=int, default=10, help="how many linked answers to print")
    args = parser.parse_args()
    items = {i["id"]: i for i in read_jsonl(CORPUS)}
    for row in random.Random(SEED).sample([r for r in read_jsonl(ANSWERS) if r["answer"]], args.n):
        item = items[row["id"]]
        print(f"\n=== {row['id']} | {item['doc_file']} p.{item['page']} | answer {row['answer']} | from {row['answer_source_file']}")
        print(item["text"][:500])
        print("SOLUTION:", (row["solution"] or "")[:200])


if __name__ == "__main__":
    main()
