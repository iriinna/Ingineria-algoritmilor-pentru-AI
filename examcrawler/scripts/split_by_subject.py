"""Split hand-downloaded exam PDFs that mix several subjects into one PDF per subject.

The pipeline assigns one subject to each raw PDF, but the UniBuc FMI papers put math,
Informatica and Fizica in the same file (and the 2015-2019 "Domeniul Informatica" papers put
"IV. Informatica" on the same page as the math). This script finds the section headings, cuts
the pages there (clipping a page when a heading sits in its lower part) and writes
``<out>/<year>/<subject>/<stem>.pdf``, ready for ``import-files --year --subject``.

Usage: python scripts/split_by_subject.py OUT_DIR YEAR [--pages SPEC] FILE.pdf [FILE.pdf ...]

``--pages math=1-2,programming=3-4,physics=5-6`` assigns whole pages by number instead, for
files whose headings cannot be read (broken font encoding).
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from pathlib import Path

import pymupdf

MARKERS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^(matematica(varianta|\d)|ialgebra)"), "math"),
    (re.compile(r"^(informatica(varianta|\d)|ivinformatica)"), "programming"),
    (re.compile(r"^(fizica(varianta|\d)|vfizica)"), "physics"),
]
TOP_ZONE = 0.3  # a heading in the top 30% of a page claims the whole page


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _markers(page: pymupdf.Page) -> list[tuple[float, str]]:
    found: list[tuple[float, str]] = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = _norm("".join(span["text"] for span in line["spans"]))
            for pattern, subject in MARKERS:
                if pattern.match(text):
                    found.append((line["bbox"][1], subject))
                    break
    return sorted(found)


def segments(doc: pymupdf.Document) -> list[tuple[str, int, pymupdf.Rect]]:
    """(subject, page index, clip rect) for every non-blank piece of the document."""
    out: list[tuple[str, int, pymupdf.Rect]] = []
    current = "math"
    for i, page in enumerate(doc):
        rect = page.rect
        if not page.get_text().strip() and not page.get_images():
            continue
        top = rect.y0
        for y, subject in _markers(page):
            if subject == current:
                continue
            if y - rect.y0 < TOP_ZONE * rect.height:
                current = subject
                continue
            out.append((current, i, pymupdf.Rect(rect.x0, top, rect.x1, y - 2)))
            top, current = y - 2, subject
        out.append((current, i, pymupdf.Rect(rect.x0, top, rect.x1, rect.y1)))
    return out


def page_segments(doc: pymupdf.Document, spec: str) -> list[tuple[str, int, pymupdf.Rect]]:
    out: list[tuple[str, int, pymupdf.Rect]] = []
    for item in spec.split(","):
        subject, pages = item.split("=")
        first, _, last = pages.partition("-")
        for n in range(int(first), int(last or first) + 1):
            out.append((subject, n - 1, doc[n - 1].rect))
    return out


def split(path: Path, out_dir: Path, year: int, pages: str | None = None) -> dict[str, Path]:
    src = pymupdf.open(path)
    parts: dict[str, pymupdf.Document] = {}
    for subject, index, clip in page_segments(src, pages) if pages else segments(src):
        doc = parts.setdefault(subject, pymupdf.open())
        page = doc.new_page(width=clip.width, height=clip.height)
        page.show_pdf_page(page.rect, src, index, clip=clip)
    written: dict[str, Path] = {}
    for subject, doc in parts.items():
        dest = out_dir / str(year) / subject / f"{year}_{path.stem}_{subject}.pdf"
        dest.parent.mkdir(parents=True, exist_ok=True)
        doc.save(dest, garbage=3, deflate=True)
        written[subject] = dest
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out_dir", type=Path, help="folder that receives <year>/<subject>/<stem>.pdf")
    parser.add_argument("year", type=int, help="exam year of the files")
    parser.add_argument("--pages", metavar="SPEC", help="assign whole pages, e.g. math=1-2,programming=3-4")
    parser.add_argument("files", nargs="+", type=Path, metavar="FILE.pdf")
    args = parser.parse_args(argv)
    for path in args.files:
        for subject, dest in split(path, args.out_dir, args.year, args.pages).items():
            print(f"{path} -> {subject}: {dest} ({pymupdf.open(dest).page_count} pages)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
