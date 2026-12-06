"""Text normalization: Unicode, whitespace, repeated headers/footers and boilerplate."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence

from examcrawler.config import NormalizationSettings

_RO_FIX = str.maketrans({"ş": "ș", "Ş": "Ș", "ţ": "ț", "Ţ": "Ț"})
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_BLANK_RUN = re.compile(r"\n[ \t]*\n(?:[ \t]*\n)+")
_DIGITS = re.compile(r"\d+")
# Prose punctuation only: math operators and relations (+ - = < > / ^ : ..., and "!" unless it
# ends a line) carry meaning and must survive canonicalization, or "x+2>0" and "x-2<0" hash the same.
_PROSE_PUNCT = re.compile(r"[.,;?\"'`„”“‘’«»…]|!+(?=\s*(?:\n|$))")
_SYMBOL = re.compile(r"([^\w\s])", re.UNICODE)
_MINUS_VARIANTS = str.maketrans({"\u2212": "-", "\u2013": "-", "\u2014": "-"})
# A line that opens an answer option or a numbered exercise is content, never a running
# header/footer, even when masking its digits makes it repeat ("E) 4" / "E) 12").
_CONTENT_LINE = re.compile(r"^\s*(?:[A-Ea-e][.)]|\(?\d{1,3}[.)])(?:\s|$)")
_WS = re.compile(r"\s+")

_MATH_PROTECTED = "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ℕℤℚℝℂ½⅓⅔¼¾"
_PROTECTED_RUN = re.compile("([" + re.escape(_MATH_PROTECTED) + "]+)")


def nfkc_preserving_math(text: str) -> str:
    """NFKC everywhere except runs of math-significant compatibility characters."""
    parts = _PROTECTED_RUN.split(text)
    return "".join(part if i % 2 else unicodedata.normalize("NFKC", part) for i, part in enumerate(parts))


_BREVE = re.compile("(?:(?<=\\w) )?(?:\u02d8| ?\u0306) ?([aA])")
_CIRCUMFLEX = re.compile("(?:\u02c6|\u0302) ?([aAiI\u0131])")
_CIRCUMFLEX_MAP = {"a": "â", "A": "Â", "i": "î", "\u0131": "î", "I": "Î"}
_LETTERS = "a-zA-ZăâîșțĂÂÎȘȚ"
_COMMA_IN_WORD = re.compile(rf"(?<=[{_LETTERS}])([sStT]),(?=[{_LETTERS}])")
_COMMA_WORD_SI = re.compile(rf"(?<![\w,])([sS]),i(?![{_LETTERS}0-9])")
_COMMA_WORD_START = re.compile(rf"(?<![\w,])([sStT]),(?=[{_LETTERS}]{{2}})")
_COMMA_MAP = {"s": "ș", "S": "Ș", "t": "ț", "T": "Ț"}
# LaTeX PDFs print the cedilla as its own character, after the letter ("func\u0074¸ia") or before it
# ("¸si"); NFKC turns that character into a space and a combining mark.
_LOOSE_CEDILLA = re.compile("(?: ?[\u0327\u0326]|\u00b8)")
_CEDILLA_AFTER = re.compile("([sStT])\u00b8")
_CEDILLA_BEFORE = re.compile("\u00b8([sStT])")


def repair_romanian_diacritics(text: str) -> str:
    """Rejoin detached breve/circumflex/cedilla accents and comma-below written as a comma."""
    if _LOOSE_CEDILLA.search(text):
        text = _LOOSE_CEDILLA.sub("\u00b8", unicodedata.normalize("NFC", text))
        text = _CEDILLA_AFTER.sub(lambda m: _COMMA_MAP[m.group(1)], text)
        text = _CEDILLA_BEFORE.sub(lambda m: _COMMA_MAP[m.group(1)], text)
    if "\u02d8" in text or "\u0306" in text:
        text = _BREVE.sub(lambda m: "ă" if m.group(1) == "a" else "Ă", text)
    if "\u02c6" in text or "\u0302" in text:
        text = _CIRCUMFLEX.sub(lambda m: _CIRCUMFLEX_MAP[m.group(1)], text)
    if "," in text:
        text = _COMMA_WORD_SI.sub(lambda m: _COMMA_MAP[m.group(1)] + "i", text)
        text = _COMMA_IN_WORD.sub(lambda m: _COMMA_MAP[m.group(1)], text)
        text = _COMMA_WORD_START.sub(lambda m: _COMMA_MAP[m.group(1)], text)
    return text


def normalize_text(text: str) -> str:
    """NFKC (math-preserving), CRLF->LF, Romanian diacritic unification, trailing
    whitespace trimmed, runs of >=3 blank lines collapsed to a single blank line."""
    text = repair_romanian_diacritics(text)
    text = nfkc_preserving_math(text)
    text = repair_romanian_diacritics(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n")
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    text = text.replace("\u00ad", "-")
    text = _CONTROL.sub("", text)
    text = text.translate(_RO_FIX)
    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = _BLANK_RUN.sub("\n\n", text)
    return text.strip("\n")


_BARE_NUMBER_LINE = re.compile(r"^\s*(\d{1,4})\s*$")
BARE_MODE_MIN_RUN = 30


def uses_bare_numbering(pages: Sequence[str]) -> bool:
    """True for collections that number items with a lone number per line ("254"): at least
    BARE_MODE_MIN_RUN such numbers n whose predecessor n-1 also appears as a lone number."""
    values = {int(m.group(1)) for page in pages for line in page.split("\n") if (m := _BARE_NUMBER_LINE.match(line))}
    return sum(1 for n in values if n > 1 and n - 1 in values) >= BARE_MODE_MIN_RUN


def _line_key(line: str) -> str:
    return _DIGITS.sub("#", _WS.sub(" ", line.strip().lower()))


def strip_headers_footers(
    pages: Sequence[str], min_ratio: float = 0.6, zone_ratio: float = 0.1, keep_bare_numbers: bool = False
) -> list[str]:
    """Remove lines that repeat in the top/bottom zone of >= ``min_ratio`` of pages.

    Page geometry is approximated by line position: the zone is the first/last
    ``max(2, ceil(zone_ratio * n_lines))`` non-empty lines of each page. Digits are
    masked so "Pagina 1 din 3" and "Pagina 2 din 3" count as the same line.
    """
    if len(pages) < 2:
        return list(pages)
    split_pages = [page.split("\n") for page in pages]
    zones: list[set[str]] = []
    for lines in split_pages:
        content = [i for i, line in enumerate(lines) if line.strip()]
        size = max(2, math.ceil(zone_ratio * len(content)))
        idx = set(content[:size]) | set(content[-size:])
        zones.append({_line_key(lines[i]) for i in idx})
    counts: Counter[str] = Counter()
    for zone in zones:
        counts.update(zone)
    threshold = max(2, math.ceil(min_ratio * len(pages)))
    repeated = {key for key, count in counts.items() if count >= threshold and key}

    cleaned: list[str] = []
    for lines in split_pages:
        content = [i for i, line in enumerate(lines) if line.strip()]
        size = max(2, math.ceil(zone_ratio * len(content)))
        zone_idx = set(content[:size]) | set(content[-size:])
        kept = [
            line
            for i, line in enumerate(lines)
            if not (
                i in zone_idx
                and _line_key(line) in repeated
                and not _CONTENT_LINE.match(line)
                and not (keep_bare_numbers and (_BARE_NUMBER_LINE.match(line) or re.match(r"^\s*\d{1,2}\.\s*$", line)))
            )
        ]
        cleaned.append("\n".join(kept))
    return cleaned


def remove_boilerplate(text: str, patterns: Sequence[str]) -> str:
    """Drop whole lines matching any configured boilerplate regex (case-insensitive)."""
    if not patterns:
        return text
    compiled = [re.compile(p, re.IGNORECASE) for p in patterns]
    kept = [line for line in text.split("\n") if not any(rx.search(line) for rx in compiled)]
    return "\n".join(kept)


def normalize_pages(pages: Sequence[str], settings: NormalizationSettings) -> list[str]:
    """Full per-PDF normalization pipeline, page structure preserved."""
    normalized = [normalize_text(page) for page in pages]
    normalized = strip_headers_footers(
        normalized,
        settings.header_footer_min_page_ratio,
        settings.header_footer_zone_ratio,
        keep_bare_numbers=uses_bare_numbering(normalized),
    )
    return [normalize_text(remove_boilerplate(page, settings.boilerplate_patterns)) for page in normalized]


def strip_diacritics(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def canonical_for_hash(text: str) -> str:
    """Canonical form used for exact-duplicate hashing and shingling:
    NFKC, lowercase, no diacritics, no prose punctuation, single spaces. Math symbols are kept
    as separate tokens so spacing variants ("x+2" / "x + 2") still match."""
    text = unicodedata.normalize("NFKC", text).lower().translate(_MINUS_VARIANTS)
    text = strip_diacritics(text)
    text = _PROSE_PUNCT.sub(" ", text)
    text = _SYMBOL.sub(r" \1 ", text)
    return _WS.sub(" ", text).strip()
