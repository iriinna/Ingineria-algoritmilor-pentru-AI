"""T0.8 and T1.3: counts of the corpus by source, year, exam type; pages and OCR'd pages.

Usage: python -m analysis.stats        # writes reports/counts.md and the numbers file
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from typing import Any

from pipeline.common import CORPUS, CRAWLER, REPORTS, md_table, read_jsonl, update_numbers, write_text


def page_counts(corpus: list[dict[str, Any]]) -> dict[str, int]:
    """Pages of the PDFs that have at least one corpus item, and of everything extracted."""
    docs = {c["doc_file"] for c in corpus}
    out = Counter()
    for path in (CRAWLER / "data" / "extracted").rglob("*.json"):
        pages = json.loads(path.read_text(encoding="utf-8"))["pages"]
        ocr = sum(p["is_ocr"] for p in pages)
        out["extracted_pages"] += len(pages)
        out["extracted_ocr_pages"] += ocr
        if path.relative_to(CRAWLER / "data" / "extracted").as_posix().removesuffix(".json") in docs:
            out["total_pages"] += len(pages)
            out["ocr_pages"] += ocr
    return dict(out)


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    corpus = read_jsonl(CORPUS)
    n = len(corpus)

    def by(key: str) -> Counter[Any]:
        return Counter(c[key] for c in corpus)

    sections = [f"# Corpus counts\n\n{n} items from {len(by('doc_file'))} documents."]
    for key, title in (("university", "University"), ("subject", "Subject"), ("exam_type", "Exam type"), ("extraction", "Extraction"), ("has_options", "With options")):
        rows = [(k, v, f"{v / n:.1%}") for k, v in by(key).most_common()]
        sections.append(f"## {title}\n\n" + md_table([title, "Items", "Share"], rows))
    unis = [u for u, _ in by("university").most_common()]
    cells = Counter((c["year"], c["university"]) for c in corpus)
    years = sorted(by("year"), key=lambda y: (y is None, y))
    sections.append("## Year and university\n\n" + md_table(["Year", *unis, "Total"], [(y, *(cells[(y, u)] for u in unis), by("year")[y]) for y in years]))
    cross = Counter((c["university"], c["subject"], c["exam_type"]) for c in corpus)
    sections.append("## University, subject and exam type\n\n" + md_table(["University", "Subject", "Exam type", "Items"], [(*k, v) for k, v in sorted(cross.items())]))
    pages = page_counts(corpus)
    sections.append(
        f"## Pages and OCR\n\nThe documents of the corpus have {pages['total_pages']} pages, {pages['ocr_pages']} of them read with OCR "
        f"(Tesseract, Romanian and English models, 300 dpi). With answer sheets and physics papers: {pages['extracted_pages']} pages, "
        f"{pages['extracted_ocr_pages']} with OCR."
    )
    write_text(REPORTS / "counts.md", "\n\n".join(sections))
    update_numbers(
        corpus_items=n,
        corpus_documents=len(by("doc_file")),
        corpus_by_university=dict(by("university")),
        corpus_by_subject=dict(by("subject")),
        corpus_by_exam_type=dict(by("exam_type")),
        corpus_by_extraction=dict(by("extraction")),
        corpus_by_year={str(y): by("year")[y] for y in years},
        corpus_with_options=by("has_options")[True],
        ocr_engine="Tesseract 5.4 (ron+eng, 300 dpi)",
        **pages,
    )
    print(f"{n} items; {pages}")


if __name__ == "__main__":
    main()
