"""T0.5: derived fields (year, exam_type, page, options) of the crawled items.

Usage: python -m pipeline.derived        # prints a per-source summary and the 30-item check sample
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from functools import lru_cache
from pathlib import PurePosixPath
from urllib.parse import unquote

from examcrawler.normalize.text import strip_diacritics

from pipeline.common import CONFIG, CRAWLER

YEAR_RE = re.compile(r"(?:19|20)\d{2}")
MOCK_WORDS = ("simulare", "model", "exemplu", "antrenament", "pregatire", "test-de-evaluare")
OVERRIDES = CONFIG / "exam_type_overrides.csv"
# The crawler's four exam types (team decision, 15 Dec 2026): collections are mock, the UBB
# Mate-Info contest is a real exam.
CRAWLER_TYPES = {"admission": "admission", "contest": "admission", "simulation": "mock", "practice": "mock"}


def find_year(*sources: str) -> int | None:
    """First year between 1990 and 2026, looking through the sources in order."""
    for source in sources:
        for match in YEAR_RE.finditer(source):
            if 1990 <= int(match.group()) <= 2026:
                return int(match.group())
    return None


def _fold(text: str) -> str:
    return strip_diacritics(unquote(text)).lower()


@lru_cache(maxsize=1)
def overrides() -> dict[str, str]:
    if not OVERRIDES.exists():
        return {}
    with OVERRIDES.open(encoding="utf-8", newline="") as fh:
        return {row["doc_file"]: row["exam_type"] for row in csv.DictReader(fh)}


def exam_type(doc_file: str, url: str | None, title: str, crawler_type: str) -> str:
    if doc_file in overrides():
        return overrides()[doc_file]
    if CRAWLER_TYPES[crawler_type] == "mock":
        return "mock"
    haystack = " ".join(_fold(s) for s in (PurePosixPath(doc_file).name, url or "", title))
    return "mock" if any(word in haystack for word in MOCK_WORDS) else "admission"


@lru_cache(maxsize=None)
def first_page(doc_file: str) -> str:
    path = CRAWLER / "data" / "extracted" / f"{doc_file}.json"
    pages = json.loads(path.read_text(encoding="utf-8"))["pages"]
    return pages[0]["text"] if pages else ""


def title_of(page: str) -> str:
    """The heading of a page: its first five non-empty lines."""
    return "\n".join([line for line in page.split("\n") if line.strip()][:5])


# -- answer options --------------------------------------------------------------------------

LETTERS = "ABCDEF"
_STYLES = {
    "paren": re.compile(r"(?:(?<=[\s;])|^)([A-Fa-f])\)", re.M),
    "dot": re.compile(r"(?:(?<=[\s;])|^)([A-Fa-f]) ?\.", re.M),
    "both": re.compile(r"(?:(?<=[\s;])|^)\(([A-Fa-f])\)", re.M),
    "square": re.compile(r"(?:(?<=[\s;!])|^)\[([A-Fa-f0o])\]", re.M),
    # Scans: no space after ";", and c or e read as 0 or o ("a) 2;b) 3;0) 5; d4) 7").
    "ocr": re.compile(r"(?:(?<=[\s;:.,])|^)([A-Fa-f0o])[04]?\)", re.M),
    # UBB papers print a boxed letter, extracted as a bare capital at the start of a line or after ";".
    "bare": re.compile(r"(?:^[ \t]*|(?<=;)\s*)([A-F])(?=[ \t]+\S|[ \t]*\n|[ \t]*$)", re.M),
}
# The same on one line ("A 1 B 2 C 3 D 4"): the first letter opens a line, the others follow a space.
_INLINE = re.compile(r"(?:(?<=\s)|^)([A-F])(?=\s)", re.M)

# "a) Calculati ... b) Aratati ..." are sub-questions, not options.
_VERBS = (
    r"(?:calcul|determin|demonstr|arat|afl|scri|defin|justific|preciz|verific|rezolv|studi|reprezent|deduc|stabil|"
    r"compar|explic|descri|exprim|discut|enunt|implement|propun|prezent|proiect|elabor|tras|constru|indic|"
    r"complet|modific|inlocui|descompun|gas|da)(?:[aei]|e?aza?|ea)?[tf]i\b"  # "Determinafi" is an OCR misreading
)
_TASK = re.compile(rf"\b{_VERBS}|\bsa se \w+")
_QUESTION = re.compile(r"^[.\s]*(?:ce|care|cat|cate|cati|pentru ce|se cere)\b.*\?")
_POINTS = re.compile(r"[(\[]\s*\d+\s*(?:p|puncte|pct)\b|\b\d+p\b")
# "Scrieti subprograme pentru: a) citirea unui sir; b) ..." (UBB 2013-2017) lists sub-tasks.
_SUBTASK = re.compile(r"^[.\s-]*(?:(?:citirea|tiparirea|afisarea pe ecran)\b|a citi\b|subprogram\w* pentru\b)")

_Mark = tuple[str, int, int]


def _sequences(marks: list[_Mark], same_case: bool) -> list[list[_Mark]]:
    """Every run A, B, C, ... of consecutive letters (at least three) that starts at an A."""
    runs = []
    for i, first in enumerate(marks):
        if first[0].upper() != "A":
            continue
        run = [first]
        for mark in marks[i + 1 :]:
            if same_case and mark[0] not in "0oe" and mark[0].isupper() != first[0].isupper():
                continue
            if mark[0].upper() == "A" or len(run) == len(LETTERS):
                break
            letter = LETTERS[len(run)] if len(run) < len(LETTERS) else ""
            if mark[0].upper() == letter or (mark[0] in "0oe" and letter and letter in "CE"):
                run.append(mark)
        if len(run) >= 3:
            runs.append(run)
    return runs


def _candidates(text: str) -> list[list[_Mark]]:
    """Marker runs, the most reliable first: punctuated markers, then bare capitals. Within a
    level the longest run wins, then the last one, since options close the statement."""

    def marks(pattern: re.Pattern[str]) -> list[_Mark]:
        return [(m.group(1), m.start(), m.end()) for m in pattern.finditer(text)]

    def ranked(runs: list[list[_Mark]]) -> list[list[_Mark]]:
        return sorted(runs, key=lambda r: (len(r), r[0][1]), reverse=True)

    punctuated = [marks(_STYLES[s]) for s in ("paren", "dot", "both", "square")]
    line_starts = {m.start(1) for m in re.finditer(r"^[ \t]*([A-F])", text, re.M)}
    inline = [r for r in _sequences(marks(_INLINE), True) if r[0][1] in line_starts and len(r) >= 4]
    return [
        *ranked([r for m in punctuated for r in _sequences(m, True)]),
        *ranked([r for m in punctuated for r in _sequences(m, False)]),
        *ranked(_sequences(marks(_STYLES["bare"]), True)),
        *ranked(inline),
        *ranked(_sequences(marks(_STYLES["ocr"]), True)),
    ]


def _two_columns(text: str) -> list[str] | None:
    """Options printed on two columns and extracted row by row: A, C, B, D."""
    for style in ("paren", "dot"):
        marks = [(m.group(1), m.start(), m.end()) for m in _STYLES[style].finditer(text)]
        for i in range(len(marks) - 3):
            four = marks[i : i + 4]
            if "".join(m[0] for m in four) in ("ACBD", "acbd"):
                ends = [m[1] for m in four[1:]] + [len(text)]
                by_letter = {m[0]: text[m[2] : end].strip() for m, end in zip(four, ends)}
                return [by_letter[k] for k in sorted(by_letter)]
    return None


def _sub_questions(options: list[str]) -> bool:
    folded = [" ".join(_fold(o).split()) for o in options]
    if any(_SUBTASK.match(o) for o in folded):
        return True
    tasks = [bool(_TASK.search(o) or _QUESTION.match(o)) for o in folded]
    if sum(tasks) * 2 >= len(options) or sum(bool(_POINTS.search(o)) for o in folded[:-1]) >= 2:
        return True
    # A list inside the statement ("a) initially ..., b) after ...") followed by the actual task.
    return tasks[-1] and len(folded[-1]) > 150 and sum(len(o) for o in folded[:-1]) > 20 * (len(options) - 1)


def find_options(text: str) -> list[str] | None:
    """The option texts when the statement holds A, B, C(, D, E, F) markers in sequence."""
    for run in _candidates(text):
        ends = [mark[1] for mark in run[1:]] + [len(text)]
        options = [text[mark[2] : end].strip() for mark, end in zip(run, ends)]
        if sum(not o for o in options) <= 1 and not _sub_questions(options):
            return options
    options = _two_columns(text)
    return options if options and not _sub_questions(options) else None


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    import random
    from collections import Counter

    from pipeline.crawled import load_crawled

    items, _dups = load_crawled()
    total: Counter[tuple[str, str]] = Counter()
    with_options: Counter[tuple[str, str]] = Counter()
    for item in items:
        key = (item["university"], item["subject"])
        total[key] += 1
        with_options[key] += item["has_options"]
    for key in sorted(total):
        print(*key, f"{with_options[key]}/{total[key]} with options")
    for item in random.Random(42).sample(items, 30):
        print(f"\n=== {item['id']} | {item['doc_file']} p.{item['page']} | year {item['year']} | has_options {item['has_options']}")
        print(item["text"][:900])
        print("OPTIONS:", item["options"])


if __name__ == "__main__":
    main()
