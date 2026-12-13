"""P0.4: config/collections.csv, the documents that are collections of practice questions (y) and not exams (n).

Candidates: the documents already treated as collections, those with at least 40 exercises, and those
with "culegere" in the name or the title. A person decides the column is_collection.

Usage: python -m pipeline.collection_list        # add new candidates, keeping the decisions already made
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter

from examcrawler.normalize.text import strip_diacritics
from pipeline.common import CONFIG, CORPUS, plain, read_jsonl
from pipeline.derived import first_page, title_of

PATH = CONFIG / "collections.csv"
FIELDS = ["doc_file", "university", "n_items", "title_or_filename", "is_collection"]
MIN_ITEMS = 40


def collections() -> set[str]:
    with PATH.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    undecided = [r["doc_file"] for r in rows if r["is_collection"] not in ("y", "n")]
    if undecided:
        raise SystemExit(f"{PATH}: is_collection must be y or n for {undecided}")
    return {r["doc_file"] for r in rows if r["is_collection"] == "y"}


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    items = read_jsonl(CORPUS)
    counts = Counter(i["doc_file"] for i in items)
    university = {i["doc_file"]: i["university"] for i in items}
    with PATH.open(encoding="utf-8", newline="") as fh:
        old = {r["doc_file"]: r.get("is_collection") for r in csv.DictReader(fh)}
    rows = []
    for doc, n in sorted(counts.items()):
        name = doc.rsplit("/", 1)[-1]
        title = title_of(first_page(doc)) or name
        if doc in old or n >= MIN_ITEMS or "culegere" in strip_diacritics(f"{name} {title}").lower():
            rows.append([doc, university[doc], n, plain(" ".join(title.split()))[:120], old.get(doc) or "y"])
    with PATH.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerows([FIELDS, *rows])
    for row in rows:
        print(row)


if __name__ == "__main__":
    main()
