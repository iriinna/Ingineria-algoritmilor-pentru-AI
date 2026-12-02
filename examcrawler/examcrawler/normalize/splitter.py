"""Romanian-aware exercise splitter.

Recognized at the start of a logical line (leading whitespace allowed):

* groups:        ``Subiectul I``, ``SUBIECTUL al II-lea``, ``Partea I``, ``A.`` (stand-alone or uppercase heading)
* exercises:     ``1.``, ``1)``, ``(1)``, ``1 Calculați``, ``Ex. 1``, ``Exercițiul 1``, ``Problema 1``, ``Item 1``
* roman:         ``I.``, ``II)``, ``IV.``
* sub-parts:     ``a)``, ``a.``, ``(a)``, ``i)``, ``(ii)``

Rules that keep it robust:

* A number must be followed by ``.``/``)`` and whitespace/end-of-line (so ``1.5`` never starts an
  exercise); a bare number must be followed by a capitalized word that is not a unit/points word
  (so ``1 punct`` never starts an exercise).
* Arabic numbering must be sequential (n == previous + 1) or restart at 1; otherwise the line is
  treated as continuation text (e.g. an enumerated list inside a statement).
* In programming PDFs, indented lines (>= 4 spaces or a tab) are code and are never split.
* A group header (or roman item without a real statement) followed by numbered exercises becomes
  the ``group`` of those exercises instead of an exercise itself; followed directly by sub-parts it
  is itself an exercise.
* Text before the first exercise is kept as exercise ``index=0`` only if it is longer than 40
  characters after removing exam instructions and reads like a task (fallback bucket).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from examcrawler.models import ExerciseDraft
from examcrawler.normalize.text import uses_bare_numbering

_GROUP_RE = re.compile(
    r"^\s*(?i:subiectul|subiect|partea|sec[țţt]iunea)\s+(?:(?i:al|a|nr\.?)\s*)?"
    r"(?P<tok>[IVXLC]+|\d{1,2}|[A-Z])(?:-?(?i:lea|a))?\b\.?\s*[:.\-–—]?\s*(?P<rest>.*)$"
)
_LETTER_GROUP_RE = re.compile(r"^\s*(?P<tok>[A-H])[.)](?:\s+(?P<rest>.*))?$")
_NAMED_RE = re.compile(
    r"^\s*(?P<word>(?i:ex\.|ex|exerci[țţt]iul|problema|item(?:ul)?))\s*(?P<num>\d{1,3})(?:\s*[.):]|(?=\s)|$)\s*(?P<rest>.*)$"
)
_ARABIC_RE = re.compile(r"^\s*(?:\((?P<p>\d{1,3})\)|(?P<n>\d{1,3})[.)])(?=\s|$)\s*(?P<rest>.*)$")
_BARE_RE = re.compile(r"^\s*(?P<n>\d{1,3})\s+(?P<rest>[A-ZĂÂÎȘȚŞŢ].*)$")
_BARE_LINE_RE = re.compile(r"^\s*(?P<n>\d{1,4})\s*$")
_CHAPTER_NUM_RE = re.compile(r"^\s*(?P<n>\d{1,2})\.\s*$")
_ANSWERS_RE = re.compile(r"(?i:r[ăa]spunsuri|solu[țţt]ii|rezolv[ăa]ri|indica[țţt]ii)")
BARE_MODE_MAX_GAP = 12
_OPTION_LINE_RE = re.compile(r"^\s*[A-E](?:\s|$)")
_OPTION_START_RE = re.compile(r"^\s*([A-E])[.)](?=\s|$)")
_TOC_RE = re.compile(r"^\s*(?i:cuprins|contents|tabla de materii)\b")
_ROMAN_RE = re.compile(r"^\s*(?P<tok>[IVX]{1,5})[.)](?=\s|$)\s*(?P<rest>.*)$")
_SUBPART_RE = re.compile(
    r"^\s*(?:\((?P<a>[a-h])\)|(?P<b>[a-h])[.)]|\((?P<c>i{1,3}|iv|vi{0,3}|ix|x)\)|(?P<d>i{1,3}|iv|vi{0,3}|ix|x)\))(?=\s|$)\s*(?P<rest>.*)$"
)
_UNIT_WORDS = re.compile(
    r"^(?i:punct|puncte|pct|p\b|cm|mm|km|m\b|kg|g\b|s\b|ore|ora|oră|minute|min|grade|lei|bucăți|bucati)"
)
_INSTRUCTION_RE = re.compile(
    r"(?i:toate subiectele|sunt obligatorii|din oficiu|timp(?:ul)? de lucru|se acord[ăa]|punctaj|"
    r"nota final[ăa]|barem|durata probei|candida[țt]ii|numele [șs]i prenumele)"
)
_TASK_RE = re.compile(
    r"(?i:calcula|determina|ar[ăa]ta|demonstr|rezolva|scrie[țt]i|fie\s|se consider|se d[ăa]\s|s[ăa] se|"
    r"afla[țt]i|g[ăa]si[țt]i|stabili[țt]i|verifica[țt]i|preciza[țt]i|implementa|cite[șs]te|afi[șs]a|"
    r"compute|determine|prove|write)"
)

_ROMAN_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}


def roman_to_int(token: str) -> int | None:
    token = token.upper()
    if not token or any(ch not in _ROMAN_VALUES for ch in token):
        return None
    total = 0
    for i, ch in enumerate(token):
        value = _ROMAN_VALUES[ch]
        if i + 1 < len(token) and _ROMAN_VALUES[token[i + 1]] > value:
            total -= value
        else:
            total += value
    if int_to_roman(total) != token:
        return None
    return total


def int_to_roman(value: int) -> str:
    out = []
    for number, numeral in ((100, "C"), (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while value >= number:
            out.append(numeral)
            value -= number
    return "".join(out)


def _uppercase_heading(text: str) -> bool:
    letters = [ch for ch in text if ch.isalpha()]
    if len(letters) < 4:
        return False
    return sum(1 for ch in letters if ch.isupper()) / len(letters) >= 0.7


@dataclass
class _Item:
    label: str
    page: int
    group: str | None
    container: bool = False
    group_header: bool = False
    stem: list[str] = field(default_factory=list)
    subparts: list[list[str]] = field(default_factory=list)
    children: int = 0
    dropped: bool = False
    last_option: str | None = None

    def add_text(self, line: str) -> None:
        if self.subparts:
            self.subparts[-1].append(line)
        else:
            self.stem.append(line)

    def stem_text(self) -> str:
        return "\n".join(self.stem).strip()


class ExerciseSplitter:
    def __init__(self, subject: str | None = None, min_preamble_chars: int = 40) -> None:
        self.subject = subject
        self.min_preamble_chars = min_preamble_chars

    def _is_code(self, line: str) -> bool:
        if self.subject != "programming":
            return False
        return line.startswith("\t") or (len(line) - len(line.lstrip(" ")) >= 4 and bool(line.strip()))

    @staticmethod
    def uses_bare_numbering(pages: Sequence[str]) -> bool:
        return uses_bare_numbering(pages)

    @staticmethod
    def _chapter_at(lines: list[str], i: int) -> tuple[str, int] | None:
        """("5. SIMULARE ...", index after the title) when lines[i] is "5." + an uppercase title."""
        m = _CHAPTER_NUM_RE.match(lines[i])
        if not m:
            return None
        j = i + 1
        while j < len(lines) and not lines[j].strip():
            j += 1
        if j < len(lines) and _uppercase_heading(lines[j]):
            return f"{m.group('n')}. {lines[j].strip()}", j + 1
        return None

    @staticmethod
    def _item_number_candidate(lines: list[str], i: int) -> bool:
        """An item number is followed by its statement, never directly by an answer option;
        the denominator of a stacked fraction inside an option ("A x = 1" / "5" / "B ...") is."""
        for nxt in lines[i + 1 :]:
            if nxt.strip():
                return not _OPTION_LINE_RE.match(nxt)
        return False

    def _numbering_chain(self, pages: list[list[str]]) -> set[tuple[int, int]]:
        """Positions (page, line) of the lone numbers on the longest chain in which each number
        exceeds the previous one by 1..BARE_MODE_MAX_GAP. This skips table-of-contents and page
        numbers and numbers inside formulas, which do not continue the item sequence."""
        tokens: list[tuple[int, int, int]] = []
        for p, lines in enumerate(pages):
            head = [line for line in lines if line.strip()][:3]
            if any(_TOC_RE.match(line) for line in head):
                continue
            for i, line in enumerate(lines):
                chapter = self._chapter_at(lines, i)
                if chapter and _ANSWERS_RE.search(chapter[0]):
                    break
                m = _BARE_LINE_RE.match(line)
                if m and self._item_number_candidate(lines, i):
                    tokens.append((p, i, int(m.group("n"))))
            else:
                continue
            break
        best: dict[int, tuple[int, int]] = {}
        parent: list[int] = []
        lengths: list[int] = []
        for k, (_p, _i, n) in enumerate(tokens):
            prev = max(
                (best[v] for v in range(n - BARE_MODE_MAX_GAP, n) if v in best),
                default=None,
            )
            length = 1 + (prev[0] if prev else 0)
            parent.append(prev[1] if prev else -1)
            lengths.append(length)
            old = best.get(n)
            if old is None or old[0] < length or (old[0] == length and tokens[old[1]][0] != tokens[k][0]):
                best[n] = (length, k)
        if not lengths:
            return set()
        k = max(range(len(lengths)), key=lambda x: (lengths[x], -x))
        chain: set[tuple[int, int]] = set()
        while k >= 0:
            chain.add((tokens[k][0], tokens[k][1]))
            k = parent[k]
        return chain

    def _split_bare(self, pages: Sequence[str]) -> list[ExerciseDraft]:
        """Collections numbered "254" on its own line. Chapter headings ("5." + uppercase title)
        become groups; everything from an answers chapter ("RĂSPUNSURI") on is ignored, and so is
        the front matter before the first item (cover, authors, preface)."""
        page_lines = [[line.rstrip() for line in page.split("\n")] for page in pages]
        chain = self._numbering_chain(page_lines)
        items: list[_Item] = []
        current: _Item | None = None
        group: str | None = None
        for p, lines in enumerate(page_lines):
            page_no = p + 1
            i = 0
            while i < len(lines):
                chapter = self._chapter_at(lines, i)
                if chapter:
                    if _ANSWERS_RE.search(chapter[0]):
                        return self._finalize(items, [])
                    group, i = chapter
                    current = None
                    continue
                stripped = lines[i].strip()
                if (p, i) in chain:
                    current = _Item(label=stripped, page=page_no, group=group)
                    items.append(current)
                elif current is not None:
                    current.add_text(stripped)
                i += 1
        return self._finalize(items, [])

    def split(self, pages: Sequence[str] | str) -> list[ExerciseDraft]:
        if isinstance(pages, str):
            pages = [pages]
        if self.uses_bare_numbering(pages):
            return self._split_bare(pages)
        items: list[_Item] = []
        preamble: list[tuple[int, str]] = []
        current: _Item | None = None
        group: str | None = None
        last_arabic = 0
        last_roman = 0
        any_arabic_in_group = False
        flat = [raw.rstrip() for page in pages for raw in page.split("\n")]
        pos = -1

        def start(item: _Item) -> _Item:
            items.append(item)
            return item

        for page_no, page in enumerate(pages, start=1):
            for raw in page.split("\n"):
                pos += 1
                line = raw.rstrip()
                if self._is_code(line):
                    if current is None:
                        preamble.append((page_no, line))
                    else:
                        current.add_text(line)
                    continue
                stripped = line.strip()
                if not stripped:
                    if current is None:
                        preamble.append((page_no, ""))
                    else:
                        current.add_text("")
                    continue

                m = _GROUP_RE.match(line)
                if m:
                    label = line[: m.start("rest")].strip().rstrip(".:-–— ")
                    group = label
                    last_arabic, any_arabic_in_group = 0, False
                    current = start(_Item(label=label, page=page_no, group=group, container=True, group_header=True))
                    if m.group("rest"):
                        current.stem.append(m.group("rest").strip())
                    continue
                m = _LETTER_GROUP_RE.match(line)
                if (
                    m
                    and current is not None
                    and not current.container
                    and self._is_option(current, m.group("tok"))
                    and not _uppercase_heading(m.group("rest") or "")
                    and not self._next_restarts_numbering(flat, pos)
                ):
                    current.last_option = m.group("tok")
                    current.add_text(stripped)
                    continue
                if m and (not m.group("rest") or _uppercase_heading(m.group("rest"))):
                    label = m.group("tok")
                    group = label
                    last_arabic, any_arabic_in_group = 0, False
                    current = start(_Item(label=label, page=page_no, group=group, container=True, group_header=True))
                    if m.group("rest"):
                        current.stem.append(m.group("rest").strip())
                    continue

                number: int | None = None
                rest = ""
                strict = False
                m = _NAMED_RE.match(line)
                if m:
                    number, rest = int(m.group("num")), m.group("rest")
                else:
                    m = _ARABIC_RE.match(line)
                    if m:
                        number, rest = int(m.group("p") or m.group("n")), m.group("rest")
                    else:
                        m = _BARE_RE.match(line)
                        if m and not _UNIT_WORDS.match(m.group("rest")):
                            number, rest, strict = int(m.group("n")), m.group("rest"), True
                if number is not None:
                    sequential = number == last_arabic + 1
                    acceptable = sequential if strict else (sequential or number == 1 or not any_arabic_in_group)
                    if strict and not any_arabic_in_group and number == 1:
                        acceptable = True
                    if acceptable and number > 0:
                        if current is not None and current.container and not current.subparts and not current.dropped:
                            demote = current.group_header or len(current.stem_text()) < self.min_preamble_chars
                            if demote and current.children == 0:
                                current.dropped = True
                                group = current.label if current.group_header or current.group is None else f"{current.group} / {current.label}"
                        parent = current if current is not None and current.container else None
                        if parent is None:
                            for previous in reversed(items):
                                if previous.container:
                                    parent = previous
                                    break
                        if parent is not None:
                            parent.children += 1
                        last_arabic, any_arabic_in_group = number, True
                        current = start(_Item(label=str(number), page=page_no, group=group))
                        if rest.strip():
                            current.stem.append(rest.strip())
                        continue

                m = _ROMAN_RE.match(line)
                if m:
                    value = roman_to_int(m.group("tok"))
                    if value is not None and value <= 20 and (value == last_roman + 1 or value == 1 or last_roman == 0):
                        last_roman = value
                        current = start(_Item(label=m.group("tok"), page=page_no, group=group, container=True))
                        if m.group("rest").strip():
                            current.stem.append(m.group("rest").strip())
                        continue

                m = _SUBPART_RE.match(line)
                if m and current is not None:
                    current.subparts.append([stripped])
                    current.last_option = None
                    continue

                if current is None:
                    preamble.append((page_no, stripped))
                else:
                    m = _OPTION_START_RE.match(line)
                    if m:
                        current.last_option = m.group(1)
                    current.add_text(stripped)

        return self._finalize(items, preamble)

    @staticmethod
    def _is_option(item: _Item, letter: str) -> bool:
        """A lone "A)"/"B." inside a numbered exercise is its next answer option, not a group."""
        if item.last_option is None:
            return letter == "A"
        return ord(letter) == ord(item.last_option) + 1

    @staticmethod
    def _next_restarts_numbering(lines: list[str], pos: int) -> bool:
        """True when the next non-empty line is exercise 1: a letter just before it heads a new
        group ("B." + "1. ...") rather than being the previous exercise's next option."""
        for nxt in lines[pos + 1 :]:
            if not nxt.strip():
                continue
            m = _NAMED_RE.match(nxt) or _ARABIC_RE.match(nxt)
            if not m:
                return False
            number = m.groupdict().get("num") or m.groupdict().get("p") or m.groupdict().get("n")
            return number is not None and int(number) == 1
        return False

    def _finalize(self, items: list[_Item], preamble: list[tuple[int, str]]) -> list[ExerciseDraft]:
        drafts: list[ExerciseDraft] = []
        kept_lines = [(p, line) for p, line in preamble if line and not _INSTRUCTION_RE.search(line)]
        preamble_text = "\n".join(line for _p, line in kept_lines).strip()
        if len(preamble_text) > self.min_preamble_chars and _TASK_RE.search(preamble_text):
            drafts.append(
                ExerciseDraft(index=0, text=preamble_text, subparts=[], source_page=kept_lines[0][0], label=None, group=None)
            )

        index = 0
        for item in items:
            if item.dropped:
                continue
            text = item.stem_text()
            subparts = ["\n".join(sp).strip() for sp in item.subparts if "\n".join(sp).strip()]
            if item.container and not subparts and item.children > 0 and len(text) < self.min_preamble_chars:
                continue
            if not text and not subparts:
                continue
            if item.group_header:
                text = f"{item.label} {text}".strip() if text else item.label
            elif not text:
                text = item.label
            index += 1
            drafts.append(
                ExerciseDraft(
                    index=index,
                    text=text,
                    subparts=subparts,
                    source_page=item.page,
                    label=item.label,
                    group=None if item.group_header else item.group,
                )
            )
        return drafts


def split_exercises(pages: Sequence[str] | str, subject: str | None = None) -> list[ExerciseDraft]:
    return ExerciseSplitter(subject=subject).split(pages)
