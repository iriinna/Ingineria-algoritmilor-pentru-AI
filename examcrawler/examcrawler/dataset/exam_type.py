"""Guess what kind of test a PDF is from its file name/URL and the page that links it."""

from __future__ import annotations

import re
from collections.abc import Iterable
from urllib.parse import unquote

from examcrawler.config import fold_text
from examcrawler.models import ExamType

# Tried in order on fold_text() output (lowercase, no diacritics, separators as spaces).
_RULES: tuple[tuple[re.Pattern[str], ExamType], ...] = (
    (re.compile(r"\bsimular(e|ea|i|ii)\b"), "simulation"),
    (re.compile(r"\bconcurs(ul)? mate ?info\b"), "contest"),
    (re.compile(r"\bprobleme si teste\b|\bteste grila\b|\bconsultatii(le)?\b"), "practice"),
)


def _match(value: str) -> ExamType | None:
    folded = fold_text(unquote(value))
    return next((exam_type for pattern, exam_type in _RULES if pattern.search(folded)), None)


def guess_exam_type(names: Iterable[str], source_pages: Iterable[str], default: ExamType) -> ExamType:
    """``names`` (paths, download URLs) describe the file itself, so they win over
    ``source_pages``; the adapter's ``default`` applies when neither says anything."""
    for value in (*names, *source_pages):
        if (found := _match(value)) is not None:
            return found
    return default
