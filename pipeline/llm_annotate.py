"""P5: topic, item type and difficulty of every exercise, set by a language model.

Needs annotation/guide_v1.md and the duplicate threshold (P1.4).

Usage:
  python -m pipeline.llm_annotate --dry-run            # nothing is sent: shows one request and the size of the run
  python -m pipeline.llm_annotate --run-id try --limit 20
  python -m pipeline.llm_annotate --run-id full        # run again with the same id to resume
  python -m pipeline.llm_annotate --partial            # sends nothing: saves the labels that the run has so far

Output: annotation/llm_labels.jsonl, annotation/llm_runs/<run_id>.jsonl, reports/llm_failures.csv
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any

import yaml

from pipeline.common import ANNOTATION, CORPUS, CRAWLER, NUMBERS, REPORTS, full_text, rate, read_jsonl, update_numbers, write_jsonl
from pipeline.guide import GUIDE_V1
from pipeline.labels import DIFFICULTIES, ITEM_TYPES, TOPICS
from pipeline.llm import EFFORTS, MODEL, RUNS, connect, estimate, request, run, sha256

LABELS = ANNOTATION / "llm_labels.jsonl"
FIELDS = ("topic", "item_type", "difficulty")
PER_CALL = 20  # exercises in one call
FAILURES = REPORTS / "llm_failures.csv"


def schema(subject: str) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "topic": {"type": "string", "enum": list(TOPICS[subject])},
            "item_type": {"type": "string", "enum": ITEM_TYPES},
            "difficulty": {"type": "integer", "enum": DIFFICULTIES},
        },
        "required": ["topic", "item_type", "difficulty"],
        "additionalProperties": False,
    }


def problem(subject: str, value: dict[str, Any]) -> str | None:
    allowed = {"topic": list(TOPICS[subject]), "item_type": ITEM_TYPES, "difficulty": DIFFICULTIES}
    bad = [f for f, labels in allowed.items() if value.get(f) not in labels]
    return f"invalid {', '.join(bad)}" if bad or value.keys() != allowed.keys() else None


def requests_for(items: list[dict[str, Any]], effort: str, guide_path: Path = GUIDE_V1) -> dict[str, dict[str, Any]]:
    if not guide_path.exists():
        raise SystemExit(f"{guide_path} does not exist yet")
    guide = guide_path.read_text(encoding="utf-8")
    return {
        item["id"]: request(
            guide,
            f"Subject: {item['subject']}\nUniversity: {item['university']}\nYear: {item['year'] or 'unknown'}\n\n{full_text(item)}",
            schema(item["subject"]),
            effort,
        )
        for item in items
    }


def llm_labels() -> dict[str, dict[str, Any]]:
    if not LABELS.exists():
        raise SystemExit(f"{LABELS} does not exist: run python -m pipeline.llm_annotate first (P5)")
    return {r["id"]: r for r in read_jsonl(LABELS)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run-id", default="full", help="name of the log file; the same name resumes a run")
    parser.add_argument("--limit", type=int, help="only the first N exercises, as a trial; labels are printed, not saved")
    parser.add_argument("--effort", choices=EFFORTS, default="low")
    parser.add_argument("--dry-run", action="store_true", help="send nothing")
    parser.add_argument("--partial", action="store_true", help="send nothing, save the labels of an unfinished run")
    args = parser.parse_args()
    if args.partial and args.limit:
        raise SystemExit("--partial saves a whole run: leave out --limit")

    if args.limit and args.run_id == "full" and not args.dry_run:
        raise SystemExit("a trial needs its own name: add --run-id proba")
    numbers = json.loads(NUMBERS.read_text(encoding="utf-8"))
    effort = args.effort
    items = read_jsonl(CORPUS)
    subject = {i["id"]: i["subject"] for i in items}
    requests = requests_for(items[: args.limit], effort)
    print(estimate(requests, 60, PER_CALL))
    if args.dry_run:
        print(json.dumps(next(iter(requests.values())), ensure_ascii=False, indent=2)[-1800:])
        return
    decided = numbers.get("dup_threshold")
    used = yaml.safe_load((CRAWLER / "config" / "settings.yaml").read_text(encoding="utf-8"))["dedupe"]["near_dup_threshold"]
    if decided is None:
        raise SystemExit("the duplicate threshold is not decided yet: finish P1.1 (python -m pipeline.dup_check report) first")
    if decided != used:
        raise SystemExit(f"P1.4 chose the threshold {decided} but the corpus uses {used}: see reports/dup_threshold.md")

    answers, failures = run(None if args.partial else connect(), requests, lambda i, v: problem(subject[i], v), RUNS / f"{args.run_id}.jsonl", PER_CALL)
    if args.limit:
        for i, labels in answers.items():
            print(i, labels)
        print(f"failures: {failures}")
        return
    write_jsonl(
        LABELS,
        [{"id": i, **(answers.get(i) or dict.fromkeys(("topic", "item_type", "difficulty"))), "model": MODEL, "run_id": args.run_id} for i in requests],
    )
    FAILURES.parent.mkdir(parents=True, exist_ok=True)
    with FAILURES.open("w", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerows([("id", "problem"), *failures.items()])
    share = len(answers) / len(requests)
    update_numbers(
        llm_model=MODEL,
        llm_effort=effort,
        llm_guide_sha256=sha256(GUIDE_V1.read_text(encoding="utf-8")),
        llm_labelled=rate(len(answers), len(requests)),
        llm_labelled_by_subject={s: rate(sum(subject[i] == s for i in answers), sum(v == s for v in subject.values())) for s in TOPICS},
    )
    print(f"labelled {len(answers)} of {len(requests)} ({share:.2%}); failures in {FAILURES}")
    if share < 0.99 and not args.partial:
        raise SystemExit("less than 99% of the exercises have labels: look at the failures before going on")


if __name__ == "__main__":
    main()
