"""Romanian diacritic repair and the lone-number ("254") splitting mode."""

from __future__ import annotations

import pytest

from examcrawler.config import NormalizationSettings
from examcrawler.normalize.splitter import ExerciseSplitter
from examcrawler.normalize.text import normalize_pages, normalize_text


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Teste Gril˘a de Matematic˘a", "Teste Grilă de Matematică"),
        ("Dac ̆a f(x) = x2", "Dacă f(x) = x2"),
        ("ANALIZ ˘A MATEMATIC ˘A", "ANALIZĂ MATEMATICĂ"),
        ("Cˆampian, ˆın, Sˆınt˘am˘arian", "Câmpian, în, Sîntămărian"),
        ("a ˆın care", "a în care"),
        ("ecuat,iei, x1 s,i x2, s,tiint,a", "ecuației, x1 și x2, știința"),
        ("S,i apoi", "Și apoi"),
    ],
)
def test_repairs_detached_diacritics(raw: str, expected: str) -> None:
    assert normalize_text(raw) == expected


@pytest.mark.parametrize("text", ["fie s,t ∈ R", "(s,t)", 'printf("%s,%d", a,b)', "x^2 + y^a", "a,b,c", "int s,t;"])
def test_leaves_math_and_code_alone(text: str) -> None:
    assert normalize_text(text) == text


def _collection(first: int, last: int, per_page: int = 4) -> list[str]:
    pages: list[str] = ["CUPRINS\n1\nAlgebră\n1\n2\nAnaliză\n33\n3\nGeometrie\n73"]
    middle = (first + last) // 2
    for start in range(first, last + 1, per_page):
        chapter = ["1.", "ALGEBRĂ"] if start <= middle else ["2.", "ANALIZĂ MATEMATICĂ"]
        lines = [*chapter, "Teste Grilă — 2025"]
        for n in range(start, min(start + per_page, last + 1)):
            lines += [str(n), f"Fie ecuația x{n} = 1. Soluția este:", "A", "1", "2", "B 3", "C 4"]
        pages.append("\n".join(lines))
    pages.append("18.\nRĂSPUNSURI\n1: A\n2: B\n3\n4")
    return pages


def test_lone_number_collection_is_split_by_item() -> None:
    pages = normalize_pages(_collection(1, 60), NormalizationSettings())
    drafts = ExerciseSplitter(subject="math").split(pages)
    assert [d.label for d in drafts] == [str(n) for n in range(1, 61)]
    assert drafts[0].text.startswith("Fie ecuația x1 = 1.")
    assert "A\n1\n2\nB 3" in drafts[0].text
    assert drafts[0].group == "1. ALGEBRĂ" and drafts[-1].group == "2. ANALIZĂ MATEMATICĂ"
    assert all("RĂSPUNSURI" not in d.text and "CUPRINS" not in d.text for d in drafts)


def test_page_top_item_numbers_survive_header_stripping() -> None:
    pages = normalize_pages(_collection(1, 60), NormalizationSettings())
    assert pages[1].split("\n")[0] == "1."
    assert "1" in pages[1].split("\n")


def test_regular_exam_does_not_use_lone_number_mode() -> None:
    exam = "SUBIECTUL I\n1. Calculați 1 + 2.\n2. Rezolvați ecuația x = 3.\n3\n4"
    assert not ExerciseSplitter.uses_bare_numbering([exam])
    drafts = ExerciseSplitter(subject="math").split([exam])
    assert [d.label for d in drafts] == ["1", "2"]
