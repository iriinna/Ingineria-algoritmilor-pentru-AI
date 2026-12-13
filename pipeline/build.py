"""T0.3-T0.8: build data/corpus.jsonl, data/dup_members.jsonl and data/answers.jsonl.

Usage: python -m pipeline.build        # after `python -m examcrawler build-dataset` in examcrawler/
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter, defaultdict
from typing import Any

from pipeline import pii
from pipeline.answers import answer_rows, write_mismatches
from pipeline.common import ANSWERS, CONFIG, CORPUS, DUP_MEMBERS, REPORTS, md_table, update_numbers, write_jsonl, write_text
from pipeline.crawled import load_crawled
from pipeline.transcribed import build_transcribed, merge_transcribed, regroup, transcribed_rows, write_excluded
from pipeline.validate import link_errors, schema_errors

EXCLUDED = CONFIG / "excluded_items.csv"
ANSWER_OVERRIDES = CONFIG / "answer_overrides.csv"
SOLUTION_OVERRIDES = CONFIG / "solution_overrides.csv"

CHECKS = """

## Checks (15 Dec 2026)

* `exam_type`: all 14 documents classed as mock and 20 random ones classed as admission were opened. Two
  UniBuc 2015 papers were mock by mistake (the word "exemplu" is in their first exercise) and are fixed in
  `config/exam_type_overrides.csv`.
* `has_options` and `year`: 30 of 30 random items (seed 42) agree with the rule, that is, with the markers and
  the year printed in the text. The rule cannot see options whose letters were lost: 2 of the 30 items are
  scanned UPB questions with unreadable option letters and have `has_options = false`. The same holds for most
  UniBuc CTI informatics papers of 2015-2017, whose PDFs store the letters apart from the options.
"""


def drop_excluded(kept: list[dict[str, Any]], removed: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Leave out the items listed in config/excluded_items.csv, which are not exercises or repeat
    others, and their copies."""
    if not EXCLUDED.exists():
        return kept, removed
    with EXCLUDED.open(encoding="utf-8", newline="") as fh:
        ids = {row["id"] for row in csv.DictReader(fh)}
    unknown = ids - {k["id"] for k in kept}
    if unknown:
        raise SystemExit(f"config/excluded_items.csv: unknown ids {sorted(unknown)}")
    return [k for k in kept if k["id"] not in ids], [r for r in removed if r["kept_id"] not in ids]


def override_answers(kept: list[dict[str, Any]]) -> None:
    """Answers decided by hand where two sources disagree (an empty answer means null), and
    solutions that the crawler linked to another problem of the same paper."""
    by_id = {k["id"]: k for k in kept}
    with ANSWER_OVERRIDES.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            by_id[row["id"]]["answer"] = None if row["answer"] in ("", "null") else row["answer"]
    with SOLUTION_OVERRIDES.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    solutions = {r["id"]: by_id[r["solution_of"]]["solution"] for r in rows}
    for i, solution in solutions.items():
        by_id[i]["solution"] = solution


def write_derived_report(items: list[dict[str, Any]]) -> None:
    n = len(items)
    fields = [k for k in items[0] if not k.startswith("_")]
    nulls = [(f"`{f}`", c, f"{c / n:.1%}") for f in fields for c in [sum(i[f] is None for i in items)]]
    options: dict[tuple[str, str], list[bool]] = defaultdict(list)
    for i in items:
        options[(i["university"], i["subject"])].append(i["has_options"])
    text = (
        f"# Derived fields\n\n{n} items. Null values per field:\n\n{md_table(['Field', 'Null', 'Share'], nulls)}\n\n"
        "## Items with detected answer options\n\n"
        + md_table(
            ["University", "Subject", "Items", "With options"],
            [(u, s, len(v), sum(v)) for (u, s), v in sorted(options.items())],
        )
        + CHECKS
    )
    write_text(REPORTS / "derived_fields.md", text)


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    source_items, source_errors, source_schema = build_transcribed()
    if source_errors:
        raise SystemExit("validation of the transcribed items failed:\n" + "\n".join(source_errors))
    transcribed = transcribed_rows(source_items)
    crawled, removed = load_crawled()
    crawled, removed = drop_excluded(crawled, removed)
    override_answers(crawled)

    log = pii.clean_rows([*transcribed, *crawled, *removed])
    pii.write_log(log)

    corpus, dups, matches = merge_transcribed(transcribed, crawled, removed)
    regroup(corpus, dups)
    dups.sort(key=lambda d: d["id"])
    write_derived_report(corpus)

    answers = answer_rows(corpus)
    mismatched = write_mismatches()
    corpus = [{k: v for k, v in item.items() if not k.startswith("_")} for item in corpus]

    errors = [
        *schema_errors("corpus", corpus),
        *schema_errors("dup_members", dups),
        *schema_errors("answers", answers),
        *link_errors(corpus, dups, answers),
    ]
    if errors:
        raise SystemExit(f"{len(errors)} validation errors, nothing written:\n" + "\n".join(errors[:30]))
    write_jsonl(CORPUS, corpus)
    write_jsonl(DUP_MEMBERS, dups)
    write_jsonl(ANSWERS, answers)

    drafts_excluded = write_excluded(source_schema)
    rules = Counter(m["rule"] for m in matches)
    write_text(
        REPORTS / "transcribed_merge.md",
        f"# Crawled copies replaced by transcriptions\n\n{len(matches)} crawled items were replaced by "
        f"{len({m['kept_id'] for m in matches})} of the {len(transcribed)} transcribed items: {rules['similarity']} with similarity >= 0.85, "
        f"{rules['position']} because they are the same question of the same paper (LaTeX and PDF text of one formula "
        "rarely reach 0.85).\n\n"
        + md_table(["Kept item", "Crawled item", "Similarity", "Rule"], [tuple(m.values()) for m in matches]),
    )
    update_numbers(
        corpus_items=len(corpus),
        dup_members=len(dups),
        dup_groups=len({c["near_dup_group"] for c in corpus if c["near_dup_group"]}),
        transcribed_items=len(transcribed),
        transcribed_drafts_excluded=drafts_excluded,
        crawled_replaced=len(matches),
        answers_linked=sum(a["answer"] is not None for a in answers),
        solutions_linked=sum(a["solution"] is not None for a in answers),
        answer_mismatch_docs=mismatched,
        pii_lines_removed=len(log),
    )
    print(f"corpus={len(corpus)} duplicates={len(dups)} answers={len(answers)} replaced copies={dict(rules)} pii lines={len(log)}")


if __name__ == "__main__":
    main()
