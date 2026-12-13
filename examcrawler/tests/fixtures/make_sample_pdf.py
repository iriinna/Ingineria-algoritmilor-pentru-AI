"""Regenerate tests/fixtures/sample_subject.pdf (committed; run only if the fixture must change).

Usage:  python tests/fixtures/make_sample_pdf.py
"""

from __future__ import annotations

from pathlib import Path

try:
    import pymupdf as fitz
except ImportError:
    import fitz

HERE = Path(__file__).resolve().parent

PAGES = [
    [
        "Universitatea Exemplu din București",
        "Concurs de admitere 2023 - Matematică",
        "",
        "Toate subiectele sunt obligatorii. Se acordă 10 puncte din oficiu.",
        "SUBIECTUL I (30 de puncte)",
        "1. Calculați suma primilor 20 de termeni ai progresiei aritmetice cu primul termen 3 și rația 4.",
        "2. Determinați numărul real m pentru care ecuația x² - 2mx + 9 = 0 are două soluții reale egale.",
        "3. Rezolvați în mulțimea numerelor reale ecuația 2 la puterea x egal cu 8.",
        "",
        "Pagina 1 din 2",
    ],
    [
        "Universitatea Exemplu din București",
        "SUBIECTUL al II-lea (30 de puncte)",
        "a) Arătați că determinantul matricei A este egal cu 2 pentru orice număr real a.",
        "b) Determinați inversa matricei A în cazul a = 1.",
        "Problema 1. Se consideră funcția f definită pe mulțimea numerelor reale prin f(x) = x³ - 3x.",
        "Calculați derivata funcției f și determinați intervalele de monotonie ale funcției.",
        "Problema 2. Calculați suma primilor 20 de termeni ai progresiei aritmetice cu primul termen 3 și rația 4.",
        "",
        "Pagina 2 din 2",
    ],
]


def _font_file() -> str | None:
    for candidate in (
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/Library/Fonts/Arial.ttf"),
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def main() -> None:
    font_file = _font_file()
    doc = fitz.open()
    for lines in PAGES:
        page = doc.new_page(width=595, height=842)
        if font_file:
            page.insert_font(fontname="body", fontfile=font_file)
        y = 60.0
        for line in lines:
            if line:
                page.insert_text((50, y), line, fontsize=10, fontname="body" if font_file else "helv")
            y += 18
    doc.set_metadata({"title": "Sample admission subject", "author": "examcrawler tests"})
    out = HERE / "sample_subject.pdf"
    doc.subset_fonts()
    doc.save(out, garbage=4, deflate=True)
    doc.close()
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
