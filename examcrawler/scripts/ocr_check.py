"""Report whether OCR works and how much of the extracted text still needs it.

Run from the examcrawler/ folder:  python scripts/ocr_check.py
Compare the numbers before and after `extract --force` + `build-dataset`.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from examcrawler.extract.ocr import ocr_available  # noqa: E402
from examcrawler.extract.pdf import looks_garbled  # noqa: E402

MIN_CHARS = 50


def count_pages(root: Path = ROOT) -> tuple[int, int, int, int, Counter[str]]:
    """(pages, OCR'd pages, empty pages, garbled pages, empty pages per adapter)."""
    pages = ocr_pages = empty = garbled = 0
    empty_by_adapter: Counter[str] = Counter()
    for path in sorted((root / "data" / "extracted").rglob("*.json")):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        adapter = path.relative_to(root / "data" / "extracted").parts[0]
        for page in doc.get("pages", []):
            pages += 1
            ocr_pages += bool(page.get("is_ocr"))
            text = page.get("text", "")
            if len(text.strip()) < MIN_CHARS:
                empty += 1
                empty_by_adapter[adapter] += 1
            elif looks_garbled(text):
                garbled += 1
    return pages, ocr_pages, empty, garbled, empty_by_adapter


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=ROOT, help="project folder that holds data/ (default: examcrawler/)")
    root = parser.parse_args(argv).root
    ok = ocr_available()
    print(f"OCR available: {ok}")
    if ok:
        import pytesseract

        langs = pytesseract.get_languages(config="")
        print(f"  tesseract {pytesseract.get_tesseract_version()}  languages: {', '.join(langs)}")
        if "ron" not in langs:
            print("  WARNING: 'ron' language pack missing; Romanian diacritics will be poor")

    pages, ocr_pages, empty, garbled, empty_by_adapter = count_pages(root)
    print(f"pages: {pages}  OCR'd: {ocr_pages}  still empty (<{MIN_CHARS} chars): {empty}  garbled: {garbled}")
    print(f"  empty pages by adapter: {dict(empty_by_adapter.most_common())}")

    index = json.loads((root / "data" / "dataset" / "index.json").read_text(encoding="utf-8"))
    zero = [d["path"] for d in index["documents"] if d["exercise_count"] == 0]
    total = sum(d["exercise_count"] for d in index["documents"])
    print(f"dataset: {len(index['documents'])} documents, {total} exercises, {len(zero)} with 0 exercises")
    for p in zero:
        print(f"  0 exercises: {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
