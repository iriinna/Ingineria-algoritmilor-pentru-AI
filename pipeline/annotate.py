"""P7.1: data/annotated.jsonl, the corpus with the topic, item type and difficulty of every exercise.

Usage: python -m pipeline.annotate        # after `python -m pipeline.llm_annotate`
"""

from __future__ import annotations

import argparse

from pipeline.common import ANNOTATED, CORPUS, read_jsonl, write_jsonl
from pipeline.llm_annotate import FIELDS, llm_labels


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    items, labels = read_jsonl(CORPUS), llm_labels()
    if labels.keys() != {i["id"] for i in items}:
        raise SystemExit("the labels belong to another version of the corpus")
    write_jsonl(ANNOTATED, [{**i, **{f: labels[i["id"]][f] for f in FIELDS}, "label_source": "llm"} for i in items])
    print(f"{len(items)} exercises, {sum(labels[i['id']]['topic'] is not None for i in items)} with labels")


if __name__ == "__main__":
    main()
