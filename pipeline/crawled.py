"""T0.4: the crawled items in the corpus schema, plus the duplicates removed from them.

Reads what `python -m examcrawler build-dataset` wrote (examcrawler/data/dataset/) and returns
(kept items, removed duplicates). Physics is left out: the corpus schema has two subjects.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import PurePosixPath
from typing import Any

from examcrawler.crawler.manifest import DownloadManifest
from examcrawler.normalize.text import strip_diacritics

from pipeline.common import CRAWLER, read_jsonl
from pipeline.derived import exam_type, find_options, find_year, first_page, title_of

DATASET = CRAWLER / "data" / "dataset"
UNIVERSITIES = {
    "Babeș-Bolyai University": "UBB",
    "University of Bucharest": "UniBuc",
    "Politehnica Bucharest": "UPB",
    "Technical University of Cluj-Napoca": "UTCN",
    "Alexandru Ioan Cuza University of Iași": "UAIC",
    "Bucharest University of Economic Studies": "ASE",
}
FACULTIES = {"UniBuc": "FMI", "UAIC": "FII"}
SUBJECTS = {"math": "math", "programming": "informatics"}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", strip_diacritics(text).lower()).strip("-")


def _solutions() -> dict[str, dict[str, Any]]:
    """{exercise id: exercise} from the per-year files (they carry the solutions)."""
    out = {}
    for path in DATASET.rglob("*.json"):
        if path.name != "index.json":
            for exercise in json.loads(path.read_text(encoding="utf-8"))["exercises"]:
                out[exercise["id"]] = exercise
    return out


def load_crawled() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    manifest = DownloadManifest(CRAWLER / "reports" / "download_manifest.jsonl")
    exercises = _solutions()
    members = [m for m in read_jsonl(DATASET / "members.jsonl") if m["subject"] in SUBJECTS]
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for member in members:
        groups[member["near_dup_group"]].append(member)

    kept: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    for m in members:
        university = UNIVERSITIES[m["university"]]
        doc_file = m["source_file"].removeprefix("data/raw/")
        urls = [u for u in manifest.urls_for_path(m["source_file"]) if u.startswith("http")]
        url = urls[0] if urls else None
        group = groups[m["near_dup_group"]]
        text = "\n".join([m["text"], *m["subparts"]])
        year = find_year(PurePosixPath(doc_file).name, url or "", first_page(doc_file)[:500]) or m["year"]
        group_id = m["near_dup_group"] if len(group) > 1 else None
        if not m["is_representative"]:
            removed.append(
                {
                    "id": f"{university.lower()}-{year}-{slug(PurePosixPath(doc_file).stem)}-{m['index']:03d}",
                    "text": text,
                    "university": university,
                    "year": year,
                    "doc_file": doc_file,
                    "near_dup_group": group_id,
                    "kept_id": m["representative_id"],
                    "similarity_to_kept": m["similarity"],
                }
            )
            continue
        exercise = exercises[m["representative_id"]]
        options = find_options(text)
        solution = exercise["solution"]
        kept.append(
            {
                "id": m["representative_id"],
                "text": text,
                "subject": SUBJECTS[m["subject"]],
                "university": university,
                "faculty": FACULTIES.get(university, m["faculty"]),
                "year": year,
                "exam_type": exam_type(doc_file, url, title_of(first_page(doc_file)), m["exam_type"]),
                "source_url": url,
                "doc_file": doc_file,
                "page": m["page"],
                "extraction": "ocr" if m["extraction"] == "ocr" else "text",
                "has_options": options is not None,
                "options": options,
                "answer": exercise["answer"],
                "solution": solution["text"] if solution else None,
                "points": None,
                "near_dup_group": group_id,
                "group_size": len(group),
                "group_universities": sorted({UNIVERSITIES[g["university"]] for g in group}),
                # Not in the corpus: used by the answer report and dropped when it is written.
                "_answer_source": exercise["answer_source"] or (solution["source_file"] if solution else None),
                "_number": exercise["number"],
            }
        )
    return kept, removed


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    kept, removed = load_crawled()
    print(f"kept={len(kept)} removed={len(removed)}")


if __name__ == "__main__":
    main()
