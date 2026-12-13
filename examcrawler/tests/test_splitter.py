from __future__ import annotations

from examcrawler.config import NormalizationSettings
from examcrawler.normalize.splitter import ExerciseSplitter, roman_to_int, split_exercises
from examcrawler.normalize.text import normalize_pages, normalize_text, strip_headers_footers


def texts(drafts: list) -> list[str]:  # type: ignore[type-arg]
    return [d.text for d in drafts]


def test_arabic_numbering_variants() -> None:
    text = "1. Calculați 2 + 2.\n2) Determinați x.\n(3) Rezolvați ecuația x = 1."
    drafts = split_exercises(text)
    assert [d.index for d in drafts] == [1, 2, 3]
    assert texts(drafts) == ["Calculați 2 + 2.", "Determinați x.", "Rezolvați ecuația x = 1."]
    assert [d.label for d in drafts] == ["1", "2", "3"]


def test_named_numbering_ex_exercitiul_problema_item() -> None:
    text = (
        "Ex. 1 Calculați limita.\n"
        "Exercițiul 2. Calculați derivata.\n"
        "Problema 3: Calculați integrala.\n"
        "Item 4 Scrieți rezultatul."
    )
    drafts = split_exercises(text)
    assert texts(drafts) == ["Calculați limita.", "Calculați derivata.", "Calculați integrala.", "Scrieți rezultatul."]


def test_bare_number_requires_capitalized_word() -> None:
    drafts = split_exercises("1 Calculați suma.\n2 Determinați produsul.")
    assert texts(drafts) == ["Calculați suma.", "Determinați produsul."]


def test_roman_numerals() -> None:
    drafts = split_exercises("I. Fie funcția f(x) = x + 1. Calculați f(2).\nII. Fie g(x) = 2x. Calculați g(3).\nIV) nu e secvențial")
    assert texts(drafts)[:2] == ["Fie funcția f(x) = x + 1. Calculați f(2).", "Fie g(x) = 2x. Calculați g(3).\nIV) nu e secvențial"]
    assert roman_to_int("IV") == 4 and roman_to_int("IIII") is None


def test_subiectul_with_subparts() -> None:
    text = (
        "SUBIECTUL I (30 de puncte)\n"
        "a) Arătați că det(A) = 1.\n"
        "b) Calculați A² - 2A.\n"
        "(c) Determinați inversa matricei A.\n"
        "Subiectul al II-lea\n"
        "i) Prima cerință.\n"
        "ii) A doua cerință."
    )
    drafts = split_exercises(text)
    assert len(drafts) == 2
    assert drafts[0].subparts == ["a) Arătați că det(A) = 1.", "b) Calculați A² - 2A.", "(c) Determinați inversa matricei A."]
    assert drafts[0].text == "SUBIECTUL I (30 de puncte)"
    assert drafts[1].subparts == ["i) Prima cerință.", "ii) A doua cerință."]
    assert drafts[1].text == "Subiectul al II-lea"


def test_group_header_becomes_group_of_numbered_exercises() -> None:
    text = "SUBIECTUL I (30 de puncte)\n1. Primul.\n2. Al doilea.\nSUBIECTUL al II-lea\n1. Al treilea."
    drafts = split_exercises(text)
    assert texts(drafts) == ["Primul.", "Al doilea.", "Al treilea."]
    assert [d.group for d in drafts] == ["SUBIECTUL I", "SUBIECTUL I", "SUBIECTUL al II-lea"]
    assert [d.index for d in drafts] == [1, 2, 3]


def test_false_positives_rejected() -> None:
    text = (
        "1. Calculați aria triunghiului.\n"
        "1 punct\n"
        "1.5 puncte pentru desen\n"
        "5. nu continuă secvența\n"
        "2. Calculați perimetrul."
    )
    drafts = split_exercises(text)
    assert len(drafts) == 2
    assert drafts[0].text == "Calculați aria triunghiului.\n1 punct\n1.5 puncte pentru desen\n5. nu continuă secvența"
    assert drafts[1].text == "Calculați perimetrul."


def test_code_block_continuity_in_programming() -> None:
    text = (
        "1. Ce afișează programul următor?\n"
        "    int main() {\n"
        "        1) int x = 3;\n"
        "\ta) cout << x;\n"
        "    }\n"
        "2. Scrieți o funcție recursivă."
    )
    drafts = ExerciseSplitter(subject="programming").split(text)
    assert len(drafts) == 2
    assert drafts[0].subparts == []
    assert "    int main() {" in drafts[0].text
    assert "        1) int x = 3;" in drafts[0].text
    assert "\ta) cout << x;" in drafts[0].text


def test_preamble_kept_only_if_task_like() -> None:
    instructions = "Toate subiectele sunt obligatorii. Se acordă 10 puncte din oficiu.\n1. Calculați 1 + 1."
    assert [d.index for d in split_exercises(instructions)] == [1]

    task = "Se consideră funcția f definită pe mulțimea numerelor reale prin f(x) = x² + 1.\n1. Calculați f(1)."
    drafts = split_exercises(task)
    assert [d.index for d in drafts] == [0, 1]
    assert drafts[0].text.startswith("Se consideră funcția")


def test_source_page_tracking() -> None:
    drafts = split_exercises(["1. Primul exercițiu.", "continuare\n2. Al doilea exercițiu."])
    assert [d.source_page for d in drafts] == [1, 2]
    assert drafts[0].text == "Primul exercițiu.\ncontinuare"


def test_fixture_text(sample_text: str) -> None:
    drafts = split_exercises(sample_text)
    assert texts(drafts) == [
        "Calculați suma 1 + 2 + 3 + 4 + 5.",
        "Determinați valoarea numărului real a pentru care 2a + 1 = 7.\nSe acordă 1.5 puncte pentru scrierea corectă a rezultatului.",
        "Rezolvați ecuația x² - 5x + 6 = 0.\n1 punct",
        "SUBIECTUL al II-lea (30 de puncte)",
        "Se consideră funcția f : ℝ → ℝ, f(x) = eˣ - x.",
        "Calculați limita șirului aₙ = (1 + 1/n)ⁿ.",
        "Fie x și y numere reale cu x + y = 3.",
        "Calculați integrala funcției g(x) = 2x pe intervalul [0, 1].",
    ]
    assert drafts[3].subparts[0] == "a) Arătați că det(A) = 1."
    assert drafts[6].group == "SUBIECTUL al III-lea / I"


def test_normalize_text_and_headers() -> None:
    assert normalize_text("a\r\nb  \n\n\n\nc") == "a\nb\n\nc"
    assert normalize_text("ş ţ x²") == "ș ț x²"
    assert normalize_text("log"+chr(0)+"(x) "+chr(0xad)+" 1") == "log(x) - 1"
    pages = [
        "Universitatea X\nAdmitere\n1. Primul\nPagina 1 din 3",
        "Universitatea X\n2. Al doilea\nPagina 2 din 3",
        "Universitatea X\n3. Al treilea\nPagina 3 din 3",
    ]
    stripped = strip_headers_footers(pages)
    assert stripped[1] == "2. Al doilea"
    cleaned = normalize_pages(pages, NormalizationSettings(boilerplate_patterns=[r"^\s*Admitere\s*$"]))
    assert cleaned[0] == "1. Primul"
