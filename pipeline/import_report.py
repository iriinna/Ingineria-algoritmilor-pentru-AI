"""T0.2: one row per hand-downloaded PDF (dataset/): what was imported from it and extracted.

Usage: python -m pipeline.import_report        # writes reports/import_report.csv and import_failures.md
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from pipeline.common import CRAWLER, REPO, REPORTS, md_table, read_jsonl, write_text

DOWNLOADS = REPO / "dataset"
_SPLIT_NAME = re.compile(r"^(20\d\d)_(.+)_(math|programming|physics)$")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _exercises_per_file() -> Counter[str]:
    """Every extracted exercise counts, the ones later removed as duplicates too."""
    return Counter(m["source_file"] for m in read_jsonl(CRAWLER / "data" / "dataset" / "members.jsonl"))


def rows() -> list[dict[str, Any]]:
    manifest = read_jsonl(CRAWLER / "reports" / "download_manifest.jsonl")
    by_sha = {m["sha256"]: m for m in manifest}
    splits: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for m in manifest:
        found = _SPLIT_NAME.match(Path(m["path"]).stem)
        if found and m["adapter"] == "unibuc":
            splits[found.group(2).replace(" ", "_")].append(m)
    exercises = _exercises_per_file()

    pdfs = sorted(DOWNLOADS.rglob("*.pdf"))
    shas = {p: _sha(p) for p in pdfs}
    folder_year: dict[Path, int] = {}
    for p in pdfs:
        if shas[p] in by_sha and p.parent != DOWNLOADS:
            folder_year.setdefault(p.parent, by_sha[shas[p]]["year"])

    out = []
    for p in pdfs:
        rel = p.relative_to(REPO).as_posix()
        row = {"file": rel, "pages": 0, "role": "", "exercises": 0, "ocr_pages": 0, "errors": "", "imported_as": ""}
        out.append(row)
        if p.stat().st_size == 0:
            row["errors"] = "the file is empty (0 bytes): download it again"
            continue
        if shas[p] in by_sha:
            sources = [by_sha[shas[p]]]
        else:
            sources = splits.get(p.stem.replace(" ", "_"), [])
            years = {m["year"] for m in sources}
            if len(years) > 1:
                sources = [m for m in sources if m["year"] == folder_year.get(p.parent)]
        if not sources:
            twin = p.with_name(p.name.replace("_RO_EN", "_RO"))
            if twin != p and twin.exists():
                row["errors"] = f"not imported: bilingual copy of {twin.name}"
            else:
                row["errors"] = "not imported"
            import pymupdf

            row["pages"] = pymupdf.open(p).page_count
            continue
        row["role"] = sources[0]["kind"]
        row["imported_as"] = "; ".join(m["path"].removeprefix("data/raw/") for m in sources)
        for m in sources:
            doc = CRAWLER / "data" / "extracted" / (m["path"].removeprefix("data/raw/") + ".json")
            if not doc.exists():
                row["errors"] = f"{row['errors']} no extracted text for {m['path']}".strip()
                continue
            pages = json.loads(doc.read_text(encoding="utf-8"))["pages"]
            row["pages"] += len(pages)
            row["ocr_pages"] += sum(page["is_ocr"] for page in pages)
            row["exercises"] += exercises[m["path"]] if m["kind"] == "subject" else 0
    return out


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    table = rows()
    REPORTS.mkdir(parents=True, exist_ok=True)
    with (REPORTS / "import_report.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(table[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(table)

    def reason(row: dict[str, Any]) -> str:
        return row["errors"] or ("answer sheet or worked solutions, linked as answers" if row["role"] == "solution" else "no exercise found")

    failures = [(r["file"], reason(r)) for r in table if not r["exercises"]]
    unexpected = sum(1 for r in table if not r["exercises"] and r["role"] != "solution")
    write_text(
        REPORTS / "import_failures.md",
        f"# PDFs with 0 exercises\n\n{len(failures)} of {len(table)} PDFs; {unexpected} of them are not answer sheets. "
        "Pages of a split file are counted once per part.\n\n" + md_table(["File", "Reason"], failures),
    )
    print(f"{len(table)} PDFs, {sum(r['exercises'] for r in table)} exercises, {len(failures)} PDFs with 0 exercises ({unexpected} not answer sheets)")


if __name__ == "__main__":
    main()
