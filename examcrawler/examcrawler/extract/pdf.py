"""PDF text extraction: PyMuPDF -> pdfplumber -> OCR, one JSON per PDF."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from examcrawler.config import ExtractionSettings, ProjectPaths
from examcrawler.extract import ocr
from examcrawler.http import sha256_file
from examcrawler.logging_setup import get_logger
from examcrawler.models import ExtractedDocument, ExtractedPage, ExtractorName, PdfMetadata
from examcrawler.reports import append_failure, read_json, write_json

log = get_logger(__name__)

_EXTRACTOR_PRIORITY: tuple[ExtractorName, ...] = ("pymupdf", "pdfplumber", "ocr")
_MATH_SYMBOLS = set("∫∬∮∑∏√∛∞≤≥≠≈≡±∓×÷·∂∇∈∉∋⊂⊃⊆⊇∪∩∅→←↔⇒⇐⇔∀∃∄∧∨¬πθλμσαβγδεφωρτΔΩΣΠ′″°ⁿ²³¹⁰⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉^")
_WORD_RE = re.compile(r"[^\W\d_]{3,}")
_CID_RE = re.compile(r"\(cid:\d+\)")


@dataclass
class ExtractStats:
    processed: int = 0
    skipped: int = 0
    failed: int = 0
    ocr_pages: int = 0
    per_group: dict[str, int] = field(default_factory=dict)


# Romanian letters, math symbols, and the Hungarian/German letters of UBB's Hungarian- and
# German-language tracks: none of these is evidence of a broken font encoding.
_LEGIT_LATIN = set("ăâîșțşţĂÂÎȘȚŞŢ°±×÷·²³¹½¼¾µ«»¬¯´¸¨\u00a0") | set("áéíóöőúüűÁÉÍÓÖŐÚÜŰäÄß")
# OCR replacing a garbled text layer must recover at least this share of its length.
_OCR_MIN_LENGTH_RATIO = 0.5


def mojibake_ratio(text: str) -> float:
    """Share of non-space chars that are Latin-1/Latin-Extended letters and symbols a Romanian
    exam never uses (ê, è, £, §, ¶, •...): what a PDF with a broken font encoding yields."""
    chars = [ch for ch in text if not ch.isspace()]
    if len(chars) < 80:
        return 0.0
    bad = sum(1 for ch in chars if (0xA0 <= ord(ch) <= 0x24F or ch == "•") and ch not in _LEGIT_LATIN)
    return bad / len(chars)


_FUNCTION_WORD_RE = re.compile(
    r"(?i)\b(?:de|este|care|pentru|din|fie|se|cu|si|și|în|in|the|is|of|und|der|die|az|egy|es|és|then|begin|if)\b"
)


def _is_symbol_soup(text: str) -> bool:
    """A font without a Unicode map can come out as plain ASCII punctuation ("$%&'()*+,0&2(1").
    Dots are not counted: they are the leaders of tables of contents and answer sheets."""
    chars = [ch for ch in text if not ch.isspace()]
    if len(chars) < 200 or _FUNCTION_WORD_RE.search(text):
        return False
    return sum(1 for ch in chars if ch.isascii() and not ch.isalnum() and ch != ".") / len(chars) > 0.25


_INK_MIN_RATIO = 0.008


def _has_ink(page: Any) -> bool:
    """True when the rendered page is visibly printed on (text drawn with unmapped fonts)."""
    samples = page.get_pixmap(dpi=40, colorspace="gray", alpha=False).samples
    return bool(samples) and sum(1 for b in samples if b < 160) / len(samples) > _INK_MIN_RATIO


def looks_garbled(text: str) -> bool:
    """Heuristic: (cid:N) glyph refs, replacement chars or control chars dominate, or the text
    is mojibake from a broken font encoding."""
    stripped = text.strip()
    if not stripped:
        return False
    bad = len(_CID_RE.findall(stripped)) * 6
    bad += sum(1 for ch in stripped if ch == "�" or (ord(ch) < 32 and ch not in "\n\t"))
    return bad / max(len(stripped), 1) > 0.3 or mojibake_ratio(stripped) > 0.2 or _is_symbol_soup(stripped)


def annotate_math(text: str) -> str:
    """Wrap lines that are clearly formulas (>=2 math symbols, no full sentence) in $$<formula>$$."""
    out: list[str] = []
    for line in text.split("\n"):
        stripped = line.strip()
        symbols = sum(1 for ch in stripped if ch in _MATH_SYMBOLS)
        words = _WORD_RE.findall(stripped)
        if symbols >= 2 and len(words) < 4 and not stripped.startswith("$$"):
            indent = line[: len(line) - len(line.lstrip())]
            out.append(f"{indent}$${stripped}$$")
        else:
            out.append(line)
    return "\n".join(out)


def _ocr_is_better(text: str, ocr_text: str) -> bool:
    """Take OCR when it finds more text, or, for a garbled text layer, when it is itself clean
    and long enough to be a real reading of the page rather than a few stray characters."""
    ocr_chars = len(ocr_text.strip())
    chars = len(text.strip())
    if looks_garbled(ocr_text):
        return False
    if ocr_chars > chars:
        return True
    return looks_garbled(text) and ocr_chars > 0 and ocr_chars >= _OCR_MIN_LENGTH_RATIO * chars


def _pdfplumber_page_text(path: Path, page_index: int) -> str:
    try:
        import pdfplumber

        with pdfplumber.open(str(path)) as pdf:
            return pdf.pages[page_index].extract_text() or ""
    except Exception as exc:
        log.debug("pdfplumber_failed", path=str(path), page=page_index + 1, error=repr(exc))
        return ""


def _parse_pdf_date(raw: str | None) -> str | None:
    if not raw:
        return None
    match = re.match(r"D:(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?", raw)
    if not match:
        return raw
    year, month, day, hour, minute, second = (g or default for g, default in zip(match.groups(), ("", "01", "01", "00", "00", "00")))
    return f"{year}-{month}-{day}T{hour}:{minute}:{second}"


def extract_pdf(path: Path, settings: ExtractionSettings, source_path: str, sha256: str) -> ExtractedDocument:
    """Extract text page by page. Raises on unreadable PDFs."""
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz  # type: ignore[no-redef]

    pages: list[ExtractedPage] = []
    with fitz.open(path) as doc:
        meta = doc.metadata or {}
        metadata = PdfMetadata(
            title=(meta.get("title") or None),
            author=(meta.get("author") or None),
            created=_parse_pdf_date(meta.get("creationDate")),
        )
        for index, page in enumerate(doc):
            page_no = index + 1
            text = page.get_text("text") or ""
            extractor: ExtractorName = "pymupdf"
            if settings.pdfplumber_fallback and (not text.strip() or looks_garbled(text)):
                alt = _pdfplumber_page_text(path, index)
                if alt.strip() and not looks_garbled(alt):
                    text, extractor = alt, "pdfplumber"

            chars = len(text.strip())
            area = max(float(page.rect.width * page.rect.height), 1.0)
            density = chars / area
            has_images = bool(page.get_images(full=False))
            needs_ocr = (
                (chars < settings.ocr_min_chars_per_page and (has_images or chars == 0 or _has_ink(page)))
                or (density < settings.ocr_min_text_density and has_images)
                or looks_garbled(text)
            )
            is_ocr = False
            if settings.ocr_enabled and needs_ocr:
                ocr_text = ocr.ocr_page(path, page_no, settings.ocr_dpi, settings.ocr_languages)
                if ocr_text is not None and _ocr_is_better(text, ocr_text):
                    text, extractor, is_ocr = ocr_text, "ocr", True
            if settings.annotate_math:
                text = annotate_math(text)
            pages.append(ExtractedPage(page_no=page_no, text=text, is_ocr=is_ocr, extractor=extractor))

    counts = Counter(p.extractor for p in pages)
    dominant: ExtractorName = "pymupdf"
    if counts:
        dominant = max(_EXTRACTOR_PRIORITY, key=lambda name: (counts.get(name, 0), -_EXTRACTOR_PRIORITY.index(name)))
    return ExtractedDocument(source_path=source_path, sha256=sha256, extractor=dominant, pages=pages, metadata=metadata)


def extracted_path_for(paths: ProjectPaths, pdf_path: Path) -> Path:
    rel = pdf_path.resolve().relative_to(paths.raw.resolve())
    return paths.extracted / rel.parent / (rel.name + ".json")


def _group_key(paths: ProjectPaths, pdf_path: Path) -> str:
    rel = pdf_path.resolve().relative_to(paths.raw.resolve())
    parts = rel.parts
    return "/".join(parts[:2]) if len(parts) >= 2 else "_"


def extract_all(
    paths: ProjectPaths,
    settings: ExtractionSettings,
    raw_dir: Path | None = None,
    force: bool = False,
) -> ExtractStats:
    """Process every PDF under ``raw_dir`` (default data/raw). Resumable: unchanged PDFs are skipped."""
    stats = ExtractStats()
    root = raw_dir or paths.raw
    if not root.resolve().is_relative_to(paths.raw.resolve()):
        raise ValueError(f"{root} is not inside the raw PDF directory {paths.raw}")
    if not root.exists():
        log.warning("raw_dir_missing", path=str(root))
        return stats
    pdfs = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf")
    for pdf_path in pdfs:
        group = _group_key(paths, pdf_path)
        out_path = extracted_path_for(paths, pdf_path)
        sha = sha256_file(pdf_path)
        if not force and out_path.is_file():
            existing = read_json(out_path, {})
            if isinstance(existing, dict) and existing.get("sha256") == sha:
                stats.skipped += 1
                stats.per_group[group] = stats.per_group.get(group, 0) + 1
                continue
        try:
            document = extract_pdf(pdf_path, settings, paths.rel(pdf_path), sha)
        except Exception as exc:
            stats.failed += 1
            log.error("extract_failed", path=paths.rel(pdf_path), error=repr(exc))
            append_failure(paths.reports, group, paths.rel(pdf_path), "extract", repr(exc))
            continue
        write_json(out_path, document.model_dump())
        stats.processed += 1
        stats.ocr_pages += sum(1 for p in document.pages if p.is_ocr)
        stats.per_group[group] = stats.per_group.get(group, 0) + 1
        log.info("extracted", path=paths.rel(pdf_path), pages=len(document.pages), extractor=document.extractor)
    _remove_orphaned(paths, root)
    return stats


def _remove_orphaned(paths: ProjectPaths, root: Path) -> None:
    """Delete extracted JSON under ``root``'s mirror whose source PDF no longer exists in raw/."""
    mirror = paths.extracted / root.resolve().relative_to(paths.raw.resolve())
    if not mirror.is_dir():
        return
    for json_path in sorted(mirror.rglob("*.pdf.json")):
        rel = json_path.relative_to(paths.extracted)
        if not (paths.raw / rel.parent / rel.name[: -len(".json")]).is_file():
            json_path.unlink()
            log.info("removed_orphaned_extracted", path=paths.rel(json_path))
