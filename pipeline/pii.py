"""T0.7: delete the lines that hold personal data (names with titles, signatures, e-mails, phones).

Usage: python -m pipeline.pii        # re-scan the published files; exit code 1 if anything is left

The deletion itself runs inside `python -m pipeline.build`, before anything is written. A line that
belongs to an exercise is kept by adding it to config/pii_allowlist.txt, one line per entry.
reports/pii_removed.csv holds the removed names, so it stays on the machine (git ignores it).
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from typing import Any

from pipeline.common import ANNOTATED, ANSWERS, CONFIG, CORPUS, DUP_MEMBERS, REPORTS, read_jsonl

ALLOWLIST = CONFIG / "pii_allowlist.txt"
LOG = REPORTS / "pii_removed.csv"
FIELDS = ("text", "solution", "options")

_NAME = r"[A-ZĂÂÎȘȚ][\w.-]+"
_TITLE = re.compile(
    rf"\b(?:[Pp]rof|PROF|[Cc]onf|CONF|[Ll]ect|LECT|[Aa]sist|ASIST|[Dd]r|DR)\.(?:\s*(?:univ|dr|ing|habil|mat)\.)*\s*{_NAME}"
)
_ROLE = re.compile(
    r"\b(?:Președinte(?:le)?|PREȘEDINTE|Secretar(?:ul)?|SECRETAR|Comisia|COMISIA|Semnătur[ai]|SEMNĂTUR[AI]|"
    r"Întocmit|ÎNTOCMIT|Verificat|VERIFICAT)\b"
)
_CREDIT = re.compile(r"^\s*(?:Autori?|Coordonatori?|Propunători?|Referenți?)\s*:")
# "Autori/Propunatori" closes a collection with the list of who proposed each item: all of it goes.
_CREDITS_HEADING = re.compile(r"^\s*(?:Autori\s*/\s*Propunători|Autori|Propunători)\s*$")
_EMAIL = re.compile(r"[\w.+-]+\s?@\s?[\w-]+\.[\w.]{2,}")
_LONG_NUMBER = re.compile(r"\+?\d[\d\s.-]{8,}")
# The long-number pattern also matches arrays, matrices and decimals, so a hit counts only when its
# digits form a phone number: Romanian (0, 40, +40 or 0040 and nine digits) or written with a "+".
_PHONE = re.compile(r"(?:\+|00)?40[237]\d{8}|0[237]\d{8}")


def _is_phone(line: str) -> bool:
    for m in _LONG_NUMBER.finditer(line):
        digits = re.sub(r"[\s.-]", "", m.group())
        if _PHONE.fullmatch(digits) or re.fullmatch(r"\+[1-9]\d{9,13}", digits):
            return True
    return False


def allowlist() -> set[str]:
    if not ALLOWLIST.exists():
        return set()
    lines = ALLOWLIST.read_text(encoding="utf-8").splitlines()
    return {line.strip() for line in lines if line.strip() and not line.startswith("# ")}


def is_pii(line: str) -> bool:
    return bool(_TITLE.search(line) or _CREDIT.match(line) or _CREDITS_HEADING.match(line) or _ROLE.search(line) or _EMAIL.search(line) or _is_phone(line))


def clean(value: str, allowed: set[str]) -> tuple[str, list[str]]:
    """(the text without its PII lines, the removed lines)."""
    kept, removed = [], []
    in_credits = False
    for line in value.split("\n"):
        in_credits = in_credits or bool(_CREDITS_HEADING.match(line))
        (removed if in_credits or (is_pii(line) and line.strip() not in allowed) else kept).append(line)
    return ("\n".join(kept).strip() if removed else value), removed


def clean_rows(rows: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
    """Clean the rows in place; returns (id, field, removed line)."""
    allowed = allowlist()
    log = []
    for row in rows:
        for field in FIELDS:
            value = row.get(field)
            if not value:
                continue
            if isinstance(value, list):
                parts = [clean(v, allowed) for v in value]
                row[field] = [p[0] for p in parts]
                removed = [line for p in parts for line in p[1]]
            else:
                row[field], removed = clean(value, allowed)
                row[field] = row[field] or None if field == "solution" else row[field]
            log += [(row["id"], field, line.strip()) for line in removed]
    return log


def write_log(log: list[tuple[str, str, str]]) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(["id", "field", "removed_line"])
        writer.writerows(log)


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    left = 0
    for path in (CORPUS, DUP_MEMBERS, ANSWERS, ANNOTATED):
        if path.exists():
            found = clean_rows(read_jsonl(path))
            left += len(found)
            print(f"{path.name}: {len(found)} lines with personal data")
            for row in found[:20]:
                print("  ", *row, sep=" | ")
    sys.exit(1 if left else 0)


if __name__ == "__main__":
    main()
