"""T0.6: validate every published file against its schema and check the links between files.

Usage: python -m pipeline.validate        # exit code 1 if there is any error
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from typing import Any

import jsonschema

from pipeline.common import ANNOTATED, ANSWERS, CORPUS, DUP_MEMBERS, read_jsonl
from pipeline.schemas import ALL

FILES = {"corpus": CORPUS, "dup_members": DUP_MEMBERS, "answers": ANSWERS, "annotated": ANNOTATED}


def schema_errors(name: str, rows: list[dict[str, Any]]) -> list[str]:
    validator = jsonschema.Draft202012Validator(ALL[name])
    errors = [
        f"{name} line {n} ({row.get('id')}): {'/'.join(map(str, e.absolute_path)) or 'item'}: {e.message[:200]}"
        for n, row in enumerate(rows, 1)
        for e in validator.iter_errors(row)
    ]
    errors += [f"{name}: id {i} appears {c} times" for i, c in Counter(r["id"] for r in rows).items() if c > 1]
    return errors


def link_errors(corpus: list[dict[str, Any]], dups: list[dict[str, Any]], answers: list[dict[str, Any]]) -> list[str]:
    """The invariants of T0.4, and the answers pointing at existing items."""
    by_id = {c["id"]: c for c in corpus}
    errors = [f"dup_members: kept_id {d['kept_id']} of {d['id']} is not in the corpus" for d in dups if d["kept_id"] not in by_id]
    errors += [f"dup_members: id {d['id']} is also in the corpus" for d in dups if d["id"] in by_id]
    errors += [f"answers: id {a['id']} is not in the corpus" for a in answers if a["id"] not in by_id]
    for a in answers:
        item = by_id.get(a["id"])
        if item and (item["answer"], item["solution"]) != (a["answer"], a["solution"]):
            errors.append(f"answers: {a['id']} differs from the corpus")
    sizes: dict[str, set[int]] = {}
    for c in corpus:
        if c["near_dup_group"]:
            sizes.setdefault(c["near_dup_group"], set()).add(c["group_size"])
        elif c["group_size"] != 1:
            errors.append(f"corpus: {c['id']} has group_size {c['group_size']} and no group")
    errors += [f"group {g}: different sizes {s}" for g, s in sizes.items() if len(s) > 1]
    total = sum(max(s) for s in sizes.values())
    expected = sum(c["near_dup_group"] is not None for c in corpus) + len(dups)
    if total != expected:
        errors.append(f"groups: the sizes add up to {total}, kept items in groups + duplicates = {expected}")
    return errors


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    rows = {name: read_jsonl(path) for name, path in FILES.items() if path.exists()}
    errors = []
    for name, data in rows.items():
        found = schema_errors(name, data)
        print(f"{FILES[name].name}: {len(data)} lines, {len(found)} errors")
        errors += found
    if {"corpus", "dup_members", "answers"} <= rows.keys():
        found = link_errors(rows["corpus"], rows["dup_members"], rows["answers"])
        print(f"links between files: {len(found)} errors")
        errors += found
    for error in errors[:50]:
        print("  ", error)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
