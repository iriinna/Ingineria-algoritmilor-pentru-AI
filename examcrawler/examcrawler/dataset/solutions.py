"""Answer sheets ("barem") and worked solutions: parse them, link each one to its exercise and
check the exam against the answer sheet.

Documents come from ``data/raw/.../<year>/<subject>/solution/`` (``import-files --kind solution``).
Four layouts are recognized by their content:

* grid:    "Barem (toate variantele)": per variant, rows "number + one letter per subject"
* slides:  FMI "Prezentarea solutiilor": pages captioned "Problema N", written for variant 1
* worked:  numbered problems, each with a "Rezolvare" part (FMI physics)
* rubric:  marking schemes by section ("I. Algebra", "SUBIECTUL al II-lea" + item numbers)
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from examcrawler.config import NormalizationSettings
from examcrawler.dedupe.deduper import DedupItem, jaccard, shingles
from examcrawler.logging_setup import get_logger
from examcrawler.models import ExtractedDocument, Solution
from examcrawler.normalize.splitter import split_exercises
from examcrawler.normalize.text import canonical_for_hash, normalize_pages, normalize_text, strip_diacritics

log = get_logger(__name__)

ANSWER_CHECK_FILE = "answer_check.json"
# A question of another variant is "the same" when its statement shares this much with variant 1.
SAME_QUESTION_MIN = 0.6
# Below this overlap the solution's own statement is reported as not being the exam question.
SAME_STATEMENT_MIN = 0.4

_COLUMNS = {"M": "math", "I": "programming", "F": "physics"}
_VARIANT_RE = re.compile(r"(?i)(?:varianta[_ ]?|_v)(\d)(?!\d)")
_PROBLEM_RE = re.compile(r"Problema\s+(\d{1,2})\b")
_SLIDE_NOISE_RE = re.compile(r"^(?:Problema\s+\d+\b.*|Concurs(?:ul)? de admitere.*)$")
_STATED_RE = re.compile(r"(?i:r[ăa]spuns(?:ul)?(?:\s+corect)?(?:\s+este)?)\s*:?\s*([A-D])(?=[).\s]|$)")
_OPTION_RE = re.compile(r"(?:^|\s)\(?([A-Da-d])\)")
_SECTION_RE = re.compile(r"^\s*(?:I|II|III|IV)\.\s*(Algebr|Analiz|Geometr|Informatic)", re.I)
_TOPIC_RE = re.compile(r"^\s*(?:(?:I|II|III|IV)\.\s*)?(Algebr|Analiz|Geometr|Informatic)", re.I)
_FII_GROUP_RE = re.compile(r"^\s*SUBIECTUL\s+(?:al\s+)?(I{1,3})\b", re.I)
_FII_ITEM_RE = re.compile(r"^(\d)\s*\.(?:\s*[a-z]\s*\)|\s|$)")
# "Raspuns corect: B", or the letter alone or with its points. "a)" and "a." label a sub-part.
_LETTER_ANSWER_RE = re.compile(
    r"^(?:r(?:[ăa]| ?)spuns\s+corect\s*:?\s*(?=[A-D][.)]?(?:\s|$))|(?=[A-D]\s*(?:$|\(?\s*\d+(?:[.,]\d+)?\s*p)))([A-D])", re.I
)


@dataclass
class Link:
    answer: str | None = None
    answer_source: str | None = None
    solution: Solution | None = None


@dataclass
class _ExamFile:
    """One exam paper (one subject of one variant)."""

    slug: str
    year: int
    subject: str
    path: str
    variant: int | None
    family: str
    session: str | None
    items: list[DedupItem] = field(default_factory=list)


def _family(name: str) -> str:
    """Which answer sheet of the year a paper belongs to: CTI, INFO and MATE sat different exams."""
    m = re.search(r"(?:^|_)(CTI|INFO|MATE)_\d{4}", name.upper())
    return m.group(1) if m else ""


def _session(name: str) -> str | None:
    m = re.search(r"(?i)[-_](iul|sep)", name)
    return m.group(1).lower() if m else None


def _dedupe_slides(pages: list[tuple[int, list[str]]]) -> list[tuple[int, list[str]]]:
    """Animated slides are exported as one page per step: drop a page the next one repeats."""
    kept: list[tuple[int, list[str]]] = []
    for i, (number, lines) in enumerate(pages):
        if not lines or (i + 1 < len(pages) and set(lines) <= set(pages[i + 1][1])):
            continue
        kept.append((number, lines))
    return kept


def option_texts(text: str) -> dict[str, str]:
    """{"A": canonical option text, ...}: the last A, B, C, D run of the statement."""
    marks = [(m.group(1).upper(), m.start(), m.end()) for m in _OPTION_RE.finditer(text)]
    for k in range(len(marks) - 1, -1, -1):
        run = marks[k : k + 4]
        if [m[0] for m in run] == ["A", "B", "C", "D"]:
            ends = [m[1] for m in run[1:]] + [len(text)]
            return {m[0]: canonical_for_hash(text[m[2] : end]) for m, end in zip(run, ends)}
    return {}


def _stem(text: str) -> str:
    """The statement without its answer options (they are shuffled between variants)."""
    cut = None
    for m in _OPTION_RE.finditer(text):
        if m.group(1).upper() == "A":
            cut = m.start()
    return text[:cut] if cut else text


def _overlap(a: str, b: str) -> float:
    return jaccard(shingles(_stem(a), 1), shingles(_stem(b), 1))


class SolutionLinker:
    def __init__(self, root: Path, normalization: NormalizationSettings) -> None:
        self.root = root
        self.normalization = normalization
        # (slug, year, family, subject, variant) -> {number: letter}
        self.grids: dict[tuple[str, int, str, str, int], dict[int, str]] = {}
        self.grid_files: dict[tuple[str, int, str], str] = {}
        # (slug, year, subject) -> {number: (stated letter, statement, Solution)}, variant 1
        self.worked: dict[tuple[str, int, str], dict[int, tuple[str | None, str, Solution]]] = {}
        # (slug, year, family, topic) -> Solution, FMI classic papers
        self.topics: dict[tuple[str, int, str, str], Solution] = {}
        # (slug, year, subject, session) -> {(group, number): (letter, Solution)}, FII papers
        self.items: dict[tuple[str, int, str, str | None], dict[tuple[str, int], tuple[str | None, Solution]]] = {}
        self.item_files: dict[tuple[str, int, str, str | None], str] = {}
        self.slugs: set[str] = set()
        self.documents: list[dict[str, Any]] = []
        self.rows: list[dict[str, Any]] = []
        self.mismatches: list[dict[str, Any]] = []

    # -- parsing -----------------------------------------------------------------------------

    def add_document(self, slug: str, year: int, subject: str, document: ExtractedDocument) -> None:
        self.slugs.add(slug)
        pages = [normalize_text(p.text) for p in document.pages]
        text = "\n".join(pages)
        plain = strip_diacritics(text)
        name = PurePosixPath(document.source_path).name
        if re.search(r"Prezentarea solu\w+ pentru", plain):
            layout, count = "slides", self._add_slides(slug, year, subject, document, pages)
        elif "toate variantele" in plain:
            layout, count = "grid", self._add_grid(slug, year, _family(name), document.source_path, text)
        elif len(re.findall(r"(?m)^\s*Rezolvare\s*$", plain)) >= 5:
            layout, count = "worked", self._add_worked(slug, year, subject, document)
        elif re.search(r"(?m)^\s*SUBIECTUL\b", plain):
            layout, count = "rubric", self._add_items(slug, year, subject, document, pages)
        else:
            layout, count = "rubric", self._add_topics(slug, year, _family(name), document, pages)
        if count == 0:
            log.warning("solution_not_parsed", path=document.source_path, layout=layout)
        self.documents.append({"file": document.source_path, "layout": layout, "parsed": count})

    def _add_grid(self, slug: str, year: int, family: str, path: str, text: str) -> int:
        head = text.rfind("Varianta")
        tokens = text[head:].split()[2:] if head >= 0 else []
        variant = total = i = 0
        columns: list[str] = []
        while i < len(tokens):
            if tokens[i] in _COLUMNS:
                variant += 1
                columns = []
                while i < len(tokens) and tokens[i] in _COLUMNS:
                    columns.append(_COLUMNS[tokens[i]])
                    i += 1
                continue
            row = tokens[i + 1 : i + 1 + len(columns)]
            if columns and tokens[i].isdigit() and len(row) == len(columns) and all(re.fullmatch("[A-D]", t) for t in row):
                for subject, letter in zip(columns, row):
                    self.grids.setdefault((slug, year, family, subject, variant), {})[int(tokens[i])] = letter
                    total += 1
                i += 1 + len(columns)
                continue
            i += 1
        self.grid_files[(slug, year, family)] = path
        return total

    def _add_slides(self, slug: str, year: int, subject: str, document: ExtractedDocument, pages: list[str]) -> int:
        groups: dict[int, list[tuple[int, list[str]]]] = defaultdict(list)
        current: int | None = None
        for number, page in enumerate(pages, start=1):
            found = _PROBLEM_RE.findall(page)
            if found:
                current = int(found[0])
            elif "Generalități" in page or re.search(r"(?m)^\s*(?:Subiect admitere|Probleme de Informatic)", page):
                current = None
            if current is None:
                continue
            lines = [s for line in page.split("\n") if (s := line.strip()) and not _SLIDE_NOISE_RE.match(s)]
            groups[current].append((number, lines))
        out = self.worked.setdefault((slug, year, subject), {})
        for problem, slides in groups.items():
            stated = [m for _n, lines in slides for m in _STATED_RE.findall("\n".join(lines))]
            # A one-slide problem has its answer annotated on the statement itself.
            body = _dedupe_slides(slides[1:]) or slides[:1]
            out[problem] = (
                stated[-1] if stated else None,
                "\n".join(slides[0][1]),
                Solution(
                    kind="worked",
                    text="\n\n".join("\n".join(lines) for _n, lines in body),
                    source_file=document.source_path,
                    source_pages=[n for n, _lines in body],
                ),
            )
        return len(groups)

    def _add_worked(self, slug: str, year: int, subject: str, document: ExtractedDocument) -> int:
        pages = normalize_pages([p.text for p in document.pages], self.normalization)
        key: dict[int, str] = {}
        for i, page in enumerate(pages):
            if re.search(r"(?m)^\s*Barem\s*$", page):
                key = {int(n): a for n, a in re.findall(r"(\d{1,2})\.\s+([A-D])\b", page)}
                pages = pages[:i]
                break
        out = self.worked.setdefault((slug, year, subject), {})
        for draft in split_exercises(pages, subject):
            if not (draft.label or "").isdigit():
                continue
            number = int(draft.label or 0)
            statement, _sep, body = "\n".join([draft.text, *draft.subparts]).partition("\nRezolvare")
            if body.strip():
                out[number] = (
                    key.get(number),
                    statement.strip(),
                    Solution(kind="worked", text=body.strip(), source_file=document.source_path, source_pages=[draft.source_page]),
                )
        return len(out)

    def _add_topics(self, slug: str, year: int, family: str, document: ExtractedDocument, pages: list[str]) -> int:
        topic: str | None = None
        texts: dict[str, list[str]] = defaultdict(list)
        where: dict[str, list[int]] = defaultdict(list)
        for number, page in enumerate(pages, start=1):
            for line in page.split("\n"):
                m = _SECTION_RE.match(line)
                if m:
                    topic = m.group(1).lower()
                if topic is None or not line.strip():
                    continue
                texts[topic].append(re.sub(r"\s*(?:\.\s*){4,}", " … ", line.strip()))
                if number not in where[topic]:
                    where[topic].append(number)
        for name, lines in texts.items():
            self.topics[(slug, year, family, name)] = Solution(
                kind="rubric", text="\n".join(lines), source_file=document.source_path, source_pages=where[name]
            )
        return len(texts)

    def _positioned_lines(self, document: ExtractedDocument) -> dict[int, list[tuple[str, float]]]:
        """{page: [(line text, x0)]} read from the PDF: item numbers stand in the left margin, while
        the numbered criteria inside an item are indented, which the plain text does not show."""
        import pymupdf

        out: dict[int, list[tuple[str, float]]] = {}
        with pymupdf.open(self.root / document.source_path) as pdf:
            for number, page in enumerate(pdf, start=1):
                rows: list[tuple[str, float]] = []
                for block in page.get_text("dict")["blocks"]:
                    for line in block.get("lines", []):
                        text = normalize_text("".join(span["text"] for span in line["spans"])).strip()
                        if text:
                            rows.append((text, line["bbox"][0]))
                out[number] = rows
        return out

    def _add_items(self, slug: str, year: int, subject: str, document: ExtractedDocument, pages: list[str]) -> int:
        if any(p.is_ocr for p in document.pages):
            # A scan loses the margins, so the criteria "1. 2. 3." inside an item cannot be told
            # from the item numbers: no link is better than a wrong one.
            return 0
        lines = self._positioned_lines(document)
        group: str | None = None
        current: tuple[str, int] | None = None
        texts: dict[tuple[str, int], list[str]] = {}
        where: dict[tuple[str, int], list[int]] = defaultdict(list)
        for page_no, rows in lines.items():
            started = group is not None
            margins: list[float] = []
            for text, x in rows:
                started = started or bool(_FII_GROUP_RE.match(text))
                if started and _FII_ITEM_RE.match(text):
                    margins.append(x)
            margin = min(margins, default=0.0)
            for text, x in rows:
                m = _FII_GROUP_RE.match(text)
                if m:
                    group, current = m.group(1).upper(), None
                    continue
                if group is None:
                    continue
                m = _FII_ITEM_RE.match(text)
                if m and x <= margin + 4 and int(m.group(1)) == (current[1] if current else 0) + 1:
                    current = (group, int(m.group(1)))
                    texts[current] = []
                    text = text[m.end(1) :].lstrip(" .")
                if current is not None and text:
                    texts[current].append(text)
                    if page_no not in where[current]:
                        where[current].append(page_no)
        parsed: dict[tuple[str, int], tuple[str | None, Solution]] = {}
        for key, body in texts.items():
            if not body:
                continue
            first = body[0]
            if len(body) > 1 and re.fullmatch(r"(?i)r[ăa]spuns(?:\s+corect)?\s*:?", first):
                first = f"{first} {body[1]}"
            m = _LETTER_ANSWER_RE.match(first)
            parsed[key] = (
                m.group(1).upper() if m else None,
                Solution(kind="rubric", text="\n".join(body), source_file=document.source_path, source_pages=where[key]),
            )
        bucket = (slug, year, subject, _session(PurePosixPath(document.source_path).name))
        self.items[bucket] = parsed
        self.item_files[bucket] = document.source_path
        return len(parsed)

    # -- linking -----------------------------------------------------------------------------

    def _mismatch(self, exam: _ExamFile, kind: str, detail: str, **extra: Any) -> None:
        self.mismatches.append({"exam": exam.path, "type": kind, "detail": detail, **extra})

    def link(self, items: list[DedupItem]) -> dict[str, Link]:
        """{item uid: Link} for every exercise, duplicates included (call before deduplication:
        the counts must cover whole papers)."""
        exams: dict[str, _ExamFile] = {}
        for item in items:
            exam = exams.get(item.source_file)
            if exam is None:
                slug, subject, year = item.bucket.split("/")
                name = PurePosixPath(item.source_file).name
                m = _VARIANT_RE.search(name)
                variant = int(m.group(1)) if m else None
                exam = _ExamFile(slug, int(year), subject, item.source_file, variant, _family(name), _session(name))
                exams[item.source_file] = exam
            exam.items.append(item)
        links: dict[str, Link] = {}
        topic_keys = {key[:3] for key in self.topics}
        for exam in exams.values():
            if exam.slug not in self.slugs:
                continue
            if exam.variant is not None and (exam.slug, exam.year, exam.family, exam.subject, exam.variant) in self.grids:
                self._link_grid(exam, exams, links)
            elif self.items.get((exam.slug, exam.year, exam.subject, exam.session)):
                self._link_items(exam, links)
            elif (exam.slug, exam.year, exam.family) in topic_keys:
                self._link_topics(exam, links)
            else:
                self._row(exam, len(exam.items), 0, "no answer sheet")
                self._mismatch(exam, "no_answer_sheet", "no readable answer sheet for this paper")
        return links

    def _row(self, exam: _ExamFile, questions: int, answers: int, status: str) -> None:
        self.rows.append(
            {
                "exam": exam.path,
                "year": exam.year,
                "subject": exam.subject,
                "variant": exam.variant,
                "questions_in_exam": questions,
                "answers_in_sheet": answers,
                "status": status,
            }
        )

    @staticmethod
    def _by_number(exam: _ExamFile) -> dict[int, DedupItem]:
        return {int(i.label): i for i in exam.items if i.label and i.label.isdigit()}

    def _link_grid(self, exam: _ExamFile, exams: dict[str, _ExamFile], links: dict[str, Link]) -> None:
        assert exam.variant is not None
        answers = self.grids[(exam.slug, exam.year, exam.family, exam.subject, exam.variant)]
        sheet = self.grid_files[(exam.slug, exam.year, exam.family)]
        questions = self._by_number(exam)
        for n in sorted(set(answers) - set(questions)):
            self._mismatch(exam, "question_missing", f"answer {n} ({answers[n]}) has no question {n} in the extracted exam", number=n)
        for n in sorted(set(questions) - set(answers)):
            self._mismatch(exam, "answer_missing", f"question {n} has no answer in the sheet", number=n)
        self._row(exam, len(questions), len(answers), "ok" if set(questions) == set(answers) else "mismatch")

        worked = self.worked.get((exam.slug, exam.year, exam.subject), {}) if exam.family == "" else {}
        target = (exam.slug, exam.year, exam.subject, exam.family, 1)
        reference = next((e for e in exams.values() if (e.slug, e.year, e.subject, e.family, e.variant) == target), None)
        first = self._by_number(reference) if reference else {}
        matches: dict[int, int] = {}
        if worked and exam.variant == 1:
            matches = {n: n for n in questions}
            self._check_worked(exam, answers, questions, worked)
        elif worked:
            matches = self._match(questions, first)
        for n, item in questions.items():
            link = links.setdefault(item.uid, Link())
            if n in answers:
                link.answer, link.answer_source = answers[n], sheet
            source = matches.get(n)
            if worked and source is None:
                self._mismatch(exam, "solution_unlinked", f"question {n} could not be matched to a variant 1 question", number=n)
            if source is None or source not in worked:
                continue
            solution = worked[source][2]
            if exam.variant != 1:
                solution = solution.model_copy(update={"reference": f"varianta 1, problema {source}"})
                self._check_option(exam, n, item, answers, source, first[source])
            link.solution = solution

    def _check_worked(
        self,
        exam: _ExamFile,
        answers: dict[int, str],
        questions: dict[int, DedupItem],
        worked: dict[int, tuple[str | None, str, Solution]],
    ) -> None:
        for n in sorted(set(questions) - set(worked)):
            self._mismatch(exam, "solution_missing", f"question {n} has no worked solution", number=n)
        for n, (stated, statement, solution) in sorted(worked.items()):
            pages = solution.source_pages
            if stated is None:
                self._mismatch(exam, "solution_answer_unstated", f"the solution of problem {n} does not name a letter", number=n, pages=pages)
            elif n in answers and stated != answers[n]:
                detail = f"problem {n}: the solution says {stated}, the answer sheet says {answers[n]}"
                self._mismatch(exam, "answer_conflict", detail, number=n, pages=pages)
            if n in questions:
                score = _overlap(statement, questions[n].full_text)
                if score < SAME_STATEMENT_MIN:
                    detail = f"problem {n}: the solution's statement shares only {score:.0%} of its words with the exam's"
                    self._mismatch(exam, "statement_differs", detail, number=n, pages=pages)

    @staticmethod
    def _match(questions: dict[int, DedupItem], first: dict[int, DedupItem]) -> dict[int, int]:
        """One-to-one pairing with the variant 1 questions, best statement overlap first."""
        scores = [(_overlap(a.full_text, b.full_text), n, k) for n, a in questions.items() for k, b in first.items()]
        out: dict[int, int] = {}
        for score, n, k in sorted(scores, key=lambda t: (-t[0], t[1], t[2])):
            if score >= SAME_QUESTION_MIN and n not in out and k not in out.values():
                out[n] = k
        return out

    def _check_option(
        self, exam: _ExamFile, n: int, item: DedupItem, answers: dict[int, str], source: int, first: DedupItem
    ) -> None:
        """The same question must have the same correct option text in every variant."""
        base = self.grids.get((exam.slug, exam.year, exam.family, exam.subject, 1), {})
        here, there = option_texts(item.full_text), option_texts(first.full_text)
        if n not in answers or source not in base or not here or sorted(here.values()) != sorted(there.values()):
            return
        mine, theirs = here[answers[n]], there[base[source]]
        if mine != theirs:
            detail = (
                f"question {n} = variant 1 question {source}, but the sheet marks {answers[n]}) {mine!r} here "
                f"and {base[source]}) {theirs!r} there"
            )
            self._mismatch(exam, "variant_conflict", detail, number=n)

    def _link_items(self, exam: _ExamFile, links: dict[str, Link]) -> None:
        bucket = (exam.slug, exam.year, exam.subject, exam.session)
        parsed = self.items[bucket]
        questions: dict[tuple[str, int], DedupItem] = {}
        for item in exam.items:
            m = _FII_GROUP_RE.match(item.group or "")
            if m and item.label and item.label.isdigit():
                questions.setdefault((m.group(1).upper(), int(item.label)), item)
        for group, n in sorted(set(parsed) - set(questions)):
            self._mismatch(exam, "question_missing", f"sheet item {group}.{n} has no question in the extracted exam", number=f"{group}.{n}")
        for group, n in sorted(set(questions) - set(parsed)):
            self._mismatch(exam, "answer_missing", f"question {group}.{n} has no item in the sheet", number=f"{group}.{n}")
        self._row(exam, len(questions), len(parsed), "ok" if set(questions) == set(parsed) else "mismatch")
        for key, item in questions.items():
            if key in parsed:
                letter, solution = parsed[key]
                links[item.uid] = Link(letter, self.item_files[bucket] if letter else None, solution)

    def _link_topics(self, exam: _ExamFile, links: dict[str, Link]) -> None:
        wanted = {"informatic"} if exam.subject == "programming" else {"algebr", "analiz", "geometr"}
        sheet = {k[3]: s for k, s in self.topics.items() if k[:3] == (exam.slug, exam.year, exam.family) and k[3] in wanted}
        found: dict[str, DedupItem] = {}
        for item in exam.items:
            m = _TOPIC_RE.match(item.text)
            if m:
                found.setdefault(m.group(1).lower(), item)
        for topic in sorted(set(sheet) - set(found)):
            self._mismatch(exam, "question_missing", f"sheet section {topic!r} has no exercise in the extracted exam")
        for topic in sorted(set(found) - set(sheet)):
            self._mismatch(exam, "answer_missing", f"exercise {topic!r} has no section in the sheet")
        self._row(exam, len(found), len(sheet), "ok" if set(found) == set(sheet) else "mismatch")
        for topic, item in found.items():
            if topic in sheet:
                links[item.uid] = Link(solution=sheet[topic])

    # -- report ------------------------------------------------------------------------------

    def report(self) -> dict[str, Any]:
        counts: dict[str, int] = defaultdict(int)
        for m in self.mismatches:
            counts[m["type"]] += 1
        return {
            "summary": {
                "exam_papers": len(self.rows),
                "papers_with_matching_counts": sum(r["status"] == "ok" for r in self.rows),
                "questions_in_exams": sum(r["questions_in_exam"] for r in self.rows),
                "answers_in_sheets": sum(r["answers_in_sheet"] for r in self.rows),
                "mismatches": dict(sorted(counts.items())),
            },
            "papers": self.rows,
            "mismatches": self.mismatches,
            "solution_documents": self.documents,
        }

    def report_markdown(self) -> str:
        summary = self.report()["summary"]
        out = ["# Exam vs. answer sheet", ""]
        out += [f"- {k.replace('_', ' ')}: {v}" for k, v in summary.items() if k != "mismatches"]
        out += ["", "## Counts", "", "| Paper | Subject | Questions | Answers | Status |", "|---|---|---|---|---|"]
        for r in self.rows:
            name = PurePosixPath(r["exam"]).name
            out.append(f"| {name} ({r['year']}) | {r['subject']} | {r['questions_in_exam']} | {r['answers_in_sheet']} | {r['status']} |")
        out += ["", f"## Mismatches ({len(self.mismatches)})", ""]
        out += [f"- **{m['type']}** {PurePosixPath(m['exam']).name}: {m['detail']}" for m in self.mismatches]
        return "\n".join(out) + "\n"
