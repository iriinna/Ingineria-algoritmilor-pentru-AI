"""Romanian-aware exercise splitter.

Recognized at the start of a logical line (leading whitespace allowed):

* groups:        ``Subiectul I``, ``SUBIECTUL al II-lea``, ``Partea I``, ``A.`` (stand-alone or uppercase heading)
* exercises:     ``1.``, ``1)``, ``(1)``, ``1 Calculati``, ``Ex. 1``, ``Exercitiul 1``, ``Problema 1``, ``Item 1``
* roman:         ``I.``, ``II)``, ``IV.``
* sub-parts:     ``a)``, ``a.``, ``(a)``, ``i)``, ``(ii)``

Rules that keep it robust:

* A number must be followed by ``.``/``)`` and whitespace/end-of-line (so ``1.5`` never starts an
  exercise); a bare number must be followed by a capitalized word that is not a unit/points word
  (so ``1 punct`` never starts an exercise).
* Arabic numbering must be sequential (n == previous + 1) or restart at 1; otherwise the line is
  treated as continuation text (e.g. an enumerated list inside a statement).
* When the numbers of a short exam form one chain 1..N (N >= 10), that chain alone delimits the
  exercises, so a numbered list inside a statement ("1. 2. 3. 4." before the answer options)
  neither restarts the numbering nor swallows the questions after it.
* Collections that print a check box after each number ("671." then "✓?") are split at the boxes
  alone; their running headers, page numbers and theory pages are dropped, and a statement shared by
  "Problemele 58. si 59." is repeated in each of them.
* In programming PDFs, indented lines (>= 4 spaces or a tab) are code and are never split.
* A group header (or roman item without a real statement) followed by numbered exercises becomes
  the ``group`` of those exercises instead of an exercise itself; followed directly by sub-parts it
  is itself an exercise.
* Three numbered things are not exercises: everything from the answers heading on ("BAREM",
  "Raspunsuri corecte", "Raspunsuri si solutii"), the notes after "Nota:" / "In atentia
  concurentilor:", and pseudocode with line numbers (kept as text of its exercise).
* Text before the first exercise is kept as exercise ``index=0`` only if it is longer than 40
  characters after removing exam instructions and reads like a task (fallback bucket).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from examcrawler.models import ExerciseDraft
from examcrawler.normalize.text import strip_diacritics, uses_bare_numbering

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
CHAIN_MIN_LENGTH = 10
CHAIN_MAX_PAGES = 12
CHAIN_MAX_STRAY_RUN = 5
_CHAIN_OPTION_RE = re.compile(r"^\s*(?:[Aa][.)]|\(a\)|\[A\])(?=\s|$|\S)")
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

# Matched on _squash(line), because PDF text has stray spaces and detached diacritics ("solut ̧ii").
_ANSWER_HEADING_RE = re.compile(
    r"^(?:Barem|BAREM|(?i:raspunsuri)(?i:corecte$|s?i(?:solutii|rezolvari|indicatii)|laprobleme))"
)
_NOTES_HEADING_RE = re.compile(r"^(?i:nota(?:importanta)?|inatentiaconcurentilor)$")
_KEY_LINE_RE = re.compile(r"^\s*1\s*[.):]\s*[A-E](?:[\s,]{1,3}[A-E]){0,4}\s*[;.]?\s*$")
NOTES_MAX_LINES = 30
_CODE_LINE_RE = re.compile(
    r"←|^\s*(?:(?i:(?:sub)?algoritm|algorithm)\s+\w+\s*\(|"
    r"(?i:dac[ăa]|pentru|c[âa]t\s*timp|if|for|while)\b.*(?i:atunci|execut[ăa]|then|execute|do)\s*$|"
    r"(?i:returneaz[ăa]|return|scrie|write)\b|(?i:altfel|else|repet[ăa]|repeat)\s*$|(?:Sf|End)[A-Z]\w*\s*$)"
)
CODE_MIN_LINES = 3
_CODE_NUMBER_RE = re.compile(r"^\s*(?P<n>\d{1,3})\.(?!\d)\s*(?P<rest>.*)$")  # also "1.Algorithm f(n):"
_LOGIC_RE = re.compile(r"[|=<>≤≥≠]")
_ONLY_OPTION_LETTERS_RE = re.compile(r"(?:[A-E][.)]\s*)+")
_CHECK_BOX_RE = re.compile(r"^\s*✓\s*\??\s*$")
CHECKED_MIN_BOXES = 30
_RUNNING_HEAD_RE = re.compile(r"^[A-ZĂÂÎȘȚ](?=.*[a-zăâîșț]{3})[\w ,.\-]*$")
RUNNING_HEAD_MIN_PAGES = 4
_THEORY_RE = re.compile(r"^(?:Teorie|Acest capitol acoperă)$")
_TEST_TITLE_RE = re.compile(r"^\s*(?:Testul\s+\d+|Subiect(?:ul)?\b.{0,40}|\d{1,2}(?:\.\d{1,2})*\s*)$")
_SHARED_BLOCK_RE = re.compile(r"^\s*Problemele\s+(?P<numbers>\d+(?:[.,\s]|și|-)*(?:\d+(?:[.,\s]|și|-)*)+)(?P<rest>.*)$")
_SHARED_BEFORE_RE = re.compile(r"\b(?:aceast[ăa]|acest|aceste|acestei|acestui|acești)\b")
_STATEMENT_START_RE = re.compile(r"^\s*(?:Fie|Se\s|Consider|Pentru|Pe\s|Un\s|O\s|Doi|În|Dac[ăa]|Avem)")
_SHARED_STATEMENT_RE = re.compile(r"(?i:problemele\s+\d+.{0,40}\bse\s+refer)")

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


def _squash(line: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", strip_diacritics(line))


def _cut_answers(page_lines: list[list[str]]) -> list[list[str]]:
    """The pages up to the answers heading: keys, marking schemes and worked solutions always
    come last and repeat the numbering of the questions."""
    for p, lines in enumerate(page_lines):
        if any(_TOC_RE.match(line) for line in [line for line in lines if line.strip()][:3]):
            continue
        for i, line in enumerate(lines):
            if "...." in line or not line.strip():
                continue
            following = next((nxt for nxt in lines[i + 1 :] if nxt.strip()), "")
            squashed = _squash(line)
            if (_ANSWER_HEADING_RE.match(squashed) and not following.lstrip().startswith(". .")) or (
                squashed.lower() == "raspunsuri" and _KEY_LINE_RE.match(following)
            ):
                return [*page_lines[:p], lines[:i]]
    return page_lines


def _blank_notes(page_lines: list[list[str]]) -> None:
    """Empty, in place, the numbered notes under "Nota:", up to the next group header, the next
    list that starts at 1, or the end of the document."""
    flat = [(p, i) for p, lines in enumerate(page_lines) for i, line in enumerate(lines) if line.strip()]
    for k, (p, i) in enumerate(flat):
        if not _NOTES_HEADING_RE.match(_squash(page_lines[p][i])):
            continue
        end = len(flat)
        for j in range(k + 1, len(flat)):
            line = page_lines[flat[j][0]][flat[j][1]]
            m = _ARABIC_RE.match(line)
            starts_list = m is not None and int(m.group("p") or m.group("n")) == 1
            if j == k + 1 and not starts_list:
                end = k
                break
            if _GROUP_RE.match(line) or (starts_list and j > k + 1):
                end = j
                break
        if k < end <= k + NOTES_MAX_LINES:
            for q, n in flat[k:end]:
                page_lines[q][n] = ""


def _numbered_code(page_lines: list[list[str]]) -> set[tuple[int, int]]:
    """Positions of the line numbers of pseudocode listings ("2. Daca n = 0 atunci", or the number
    alone with the code on the next line)."""
    flat = [(p, i) for p, lines in enumerate(page_lines) for i, line in enumerate(lines) if line.strip()]
    text = [page_lines[p][i] for p, i in flat]

    def numbered(k: int) -> tuple[int, str, int] | None:
        """(number, statement, index after it) of the numbered line at ``k``."""
        m = _CODE_NUMBER_RE.match(text[k]) if k < len(text) else None
        if m is None:
            return None
        if m.group("rest").strip():
            return int(m.group("n")), m.group("rest"), k + 1
        return (int(m.group("n")), text[k + 1], k + 2) if k + 1 < len(text) else None

    found: set[tuple[int, int]] = set()
    k = 0
    while k < len(text):
        run: list[int] = []
        code_lines, j = 0, k
        while (entry := numbered(j)) is not None and entry[0] == len(run) + 1:
            is_code = bool(_CODE_LINE_RE.search(entry[1]))
            if not run and not is_code:
                break
            code_lines += is_code
            run.append(j)
            j = entry[2]
        if len(run) >= CODE_MIN_LINES and code_lines * 2 >= len(run):
            found.update(flat[r] for r in run)
            k = j
        else:
            k += 1
    return found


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

    def _split_bare(self, page_lines: list[list[str]]) -> list[ExerciseDraft]:
        """Collections numbered "254" on its own line. Chapter headings ("5." + uppercase title)
        become groups; everything from an answers chapter ("RASPUNSURI") on is ignored, and so is
        the front matter before the first item (cover, authors, preface)."""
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

    @staticmethod
    def _has_check_boxes(page_lines: list[list[str]]) -> bool:
        return sum(bool(_CHECK_BOX_RE.match(line)) for lines in page_lines for line in lines) >= CHECKED_MIN_BOXES

    @staticmethod
    def _without_running_heads(page_lines: list[list[str]]) -> list[list[str]]:
        """Pages without their running header (one or two title lines) and page number; a theory
        page comes back empty."""
        contents = [[line for line in lines if line.strip()] for lines in page_lines]
        firsts = Counter(lines[0].strip() for lines in contents if lines)
        heads = {
            head
            for head, count in firsts.items()
            if count >= RUNNING_HEAD_MIN_PAGES and _RUNNING_HEAD_RE.match(head) and not _CODE_LINE_RE.search(head)
        }
        out: list[list[str]] = []
        for lines in contents:
            boxed = any(_CHECK_BOX_RE.match(line) for line in lines)
            if any(_THEORY_RE.match(line.strip()) for line in lines[:4]) or (
                not boxed and any(line.lstrip().startswith("•") for line in lines)
            ):
                out.append([])
                continue
            for _ in range(2):
                if lines and (lines[0].strip() in heads or lines[0].strip() == "Probleme"):
                    lines = lines[1:]
            if lines and re.fullmatch(r"\s*\d{1,4}\s*", lines[-1]):
                lines = lines[:-1]
            out.append(lines)
        return out

    @staticmethod
    def _shared_block(stem: list[str]) -> tuple[int, list[int]] | None:
        """(first line, exercise numbers) of a "Problemele 58. si 59. se refera la ..." block at the
        end of the previous exercise. When it points back ("aceasta lege"), the block starts at the
        statement before it, after the last answer option."""
        for k in range(len(stem) - 1, -1, -1):
            m = _SHARED_BLOCK_RE.match(stem[k])
            if not m:
                continue
            start = k
            last_option = max((i for i in range(k) if re.match(r"^\s*[D-F](?:[.)]|\s|$)", stem[i])), default=None)
            if last_option is not None and _SHARED_BEFORE_RE.search(" ".join([m.group("rest"), *stem[k + 1 : k + 2]])):
                start = next((i for i in range(last_option + 1, k) if _STATEMENT_START_RE.match(stem[i])), k)
            return start, [int(n) for n in re.findall(r"\d+", m.group("numbers"))]
        return None

    def _split_checked(self, page_lines: list[list[str]]) -> list[ExerciseDraft]:
        last = max(p for p, lines in enumerate(page_lines) if any(_CHECK_BOX_RE.match(line) for line in lines))
        items: list[_Item] = []
        current: _Item | None = None
        shared: list[str] = []
        shared_left = inherited = 0
        number = 0
        for p, lines in enumerate(self._without_running_heads(page_lines[: last + 1])):
            if not lines:
                current = None
            for line in lines:
                if not _CHECK_BOX_RE.match(line):
                    if current is not None:
                        current.add_text(line if self._is_code(line) else line.strip())
                    continue
                number += 1
                if current is not None:
                    m = re.fullmatch(r"\s*(\d{1,4})\.\s*", current.stem[-1]) if current.stem else None
                    if m:
                        number = int(m.group(1))
                        current.stem.pop()
                    while current.stem and _TEST_TITLE_RE.match(current.stem[-1]) and not m:
                        current.stem.pop()
                    block = self._shared_block(current.stem[inherited:])
                    if block:
                        start = inherited + block[0]
                        shared, shared_left = current.stem[start:], len(block[1])
                        del current.stem[start:]
                current = _Item(label=str(number), page=p + 1, group=None)
                inherited = len(shared) if shared_left else 0
                if shared_left:
                    current.stem.extend(shared)
                    shared_left -= 1
                items.append(current)
        return self._finalize(items, [])

    @staticmethod
    def _question_chain(
        page_lines: list[list[str]], code: set[tuple[int, int]]
    ) -> dict[tuple[int, int], tuple[int, str]]:
        """{(page, line): (number, rest)} of the question numbers 1..N of a short exam, or {} when
        the document is not numbered that way. Among all chains in which each number follows the
        previous one (a single number may be missing: unreadable scan), take the longest, preferring
        steps with an answer option "A)" in between: list items inside a statement have none."""
        if len(page_lines) > CHAIN_MAX_PAGES:
            return {}
        tokens: list[tuple[int, int, int, str, int]] = []
        options = 0
        for p, lines in enumerate(page_lines):
            for i, line in enumerate(lines):
                if _GROUP_RE.match(line):
                    return {}
                if _CHAIN_OPTION_RE.match(line):
                    options += 1
                m = _ARABIC_RE.match(line)
                if m and m.group("n") and (p, i) not in code:
                    tokens.append((p, i, int(m.group("n")), m.group("rest"), options))
        best: list[tuple[float, int, int]] = []  # (score, length, previous token)
        for k, (_p, _i, n, _rest, seen) in enumerate(tokens):
            choice = (1.0, 1, -1) if n == 1 else (float("-inf"), 0, -1)
            for j in range(k):
                step = n - tokens[j][2]
                if step not in (1, 2) or best[j][1] == 0:
                    continue
                score = best[j][0] + (1.0 if step == 1 else 0.1) + (0.5 if seen > tokens[j][4] else 0.0)
                if score > choice[0]:
                    choice = (score, best[j][1] + 1, j)
            best.append(choice)
        if not best:
            return {}
        k = max(range(len(best)), key=lambda x: (best[x][0], -x))
        if best[k][1] < CHAIN_MIN_LENGTH:
            return {}
        picked: set[int] = set()
        while k >= 0:
            picked.add(k)
            k = best[k][2]
        # A long run outside the chain is another section with its own numbering, not a list.
        run = previous = 0
        for k, token in enumerate(tokens):
            if k in picked:
                run = previous = 0
                continue
            run = run + 1 if token[2] == previous + 1 else 1
            previous = token[2]
            if run > CHAIN_MAX_STRAY_RUN:
                return {}
        return {(tokens[k][0], tokens[k][1]): (tokens[k][2], tokens[k][3]) for k in picked}

    def _split_chain(
        self, page_lines: list[list[str]], chain: dict[tuple[int, int], tuple[int, str]]
    ) -> list[ExerciseDraft]:
        items: list[_Item] = []
        preamble: list[tuple[int, str]] = []
        for p, lines in enumerate(page_lines):
            for i, line in enumerate(lines):
                if (p, i) in chain:
                    number, rest = chain[(p, i)]
                    items.append(_Item(label=str(number), page=p + 1, group=None))
                    if rest.strip():
                        items[-1].stem.append(rest.strip())
                elif items:
                    stripped = line.strip()
                    if stripped and not self._is_code(line) and _SUBPART_RE.match(line):
                        items[-1].subparts.append([stripped])
                    else:
                        items[-1].add_text(line if self._is_code(line) else stripped)
                else:
                    preamble.append((p + 1, line.strip()))
        shared = _SHARED_STATEMENT_RE.search(" ".join(line for _p, line in preamble))
        return self._finalize(items, preamble if shared else [])

    def split(self, pages: Sequence[str] | str) -> list[ExerciseDraft]:
        if isinstance(pages, str):
            pages = [pages]
        boxed = [[line.rstrip() for line in page.split("\n")] for page in pages]
        if self._has_check_boxes(boxed):
            return self._split_checked(boxed)
        page_lines = _cut_answers([[line.rstrip() for line in page.split("\n")] for page in pages])
        if self.uses_bare_numbering(["\n".join(lines) for lines in page_lines]):
            return self._split_bare(page_lines)
        _blank_notes(page_lines)
        code = _numbered_code(page_lines)
        chain = self._question_chain(page_lines, code)
        if chain:
            return self._split_chain(page_lines, chain)
        items: list[_Item] = []
        preamble: list[tuple[int, str]] = []
        current: _Item | None = None
        group: str | None = None
        last_arabic = 0
        last_roman = 0
        any_arabic_in_group = False
        flat = [line for lines in page_lines for line in lines]
        pos = -1

        def start(item: _Item) -> _Item:
            items.append(item)
            return item

        for page_no, lines in enumerate(page_lines, start=1):
            for i, line in enumerate(lines):
                pos += 1
                if self._is_code(line) or (page_no - 1, i) in code:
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
                if m and current is not None and self.subject == "programming" and self._is_code_option(m.group("rest"), flat, pos):
                    current.last_option = m.group("tok")
                    current.add_text(stripped)
                    continue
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
    def _is_code_option(rest: str | None, lines: list[str], pos: int) -> bool:
        """An answer option made of code or a logical expression, on the line of the letter or on
        the next one: "B. NU ((|x| MOD 2 = 0)" looks like an uppercase heading, but is not."""
        if rest:
            return bool(_CODE_LINE_RE.search(rest) or _LOGIC_RE.search(rest))
        following = next((nxt for nxt in lines[pos + 1 :] if nxt.strip()), "")
        return bool(_CODE_LINE_RE.search(following))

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
            if not subparts and (not text or _ONLY_OPTION_LETTERS_RE.fullmatch(text)):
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
