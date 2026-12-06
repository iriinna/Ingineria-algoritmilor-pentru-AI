"""OCR fallback: render a page at high DPI and run Tesseract (Romanian + English)."""

from __future__ import annotations

import importlib.util
import io
import shutil
from functools import lru_cache
from pathlib import Path
from typing import Any

from examcrawler.logging_setup import get_logger

log = get_logger(__name__)


@lru_cache(maxsize=1)
def ocr_available() -> bool:
    if importlib.util.find_spec("pytesseract") is None or importlib.util.find_spec("PIL") is None:
        return False
    try:
        import pytesseract

        if shutil.which("tesseract") is None and not Path(str(pytesseract.pytesseract.tesseract_cmd)).is_file():
            return False
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


def _render_with_pdf2image(pdf_path: Path, page_no: int, dpi: int) -> Any | None:
    if importlib.util.find_spec("pdf2image") is None:
        return None
    try:
        from pdf2image import convert_from_path

        images = convert_from_path(str(pdf_path), dpi=dpi, first_page=page_no, last_page=page_no)
        return images[0] if images else None
    except Exception as exc:
        log.debug("pdf2image_failed", path=str(pdf_path), page=page_no, error=repr(exc))
        return None


def _render_with_pymupdf(pdf_path: Path, page_no: int, dpi: int) -> Any | None:
    try:
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz  # type: ignore[no-redef]
        from PIL import Image

        with fitz.open(pdf_path) as doc:
            pix = doc[page_no - 1].get_pixmap(dpi=dpi)
            return Image.open(io.BytesIO(pix.tobytes("png")))
    except Exception as exc:
        log.debug("pymupdf_render_failed", path=str(pdf_path), page=page_no, error=repr(exc))
        return None


# Fewer characters than this from a page that needed OCR means Tesseract found no text block.
_MIN_OCR_CHARS = 50


def _flatten_background(image: Any) -> Any:
    """Divide by the blurred image: evens out the shadows and grey paper of phone photos, on
    which Tesseract's page segmentation otherwise finds no text at all."""
    import numpy as np
    from PIL import Image, ImageFilter

    grey = image.convert("L")
    background = np.asarray(grey.filter(ImageFilter.GaussianBlur(40)), dtype=float)
    flat = np.asarray(grey, dtype=float) / np.maximum(background, 1.0) * 255 - 40
    return Image.fromarray(np.clip(flat, 0, 255).astype("uint8"))


def ocr_page(pdf_path: Path, page_no: int, dpi: int = 300, languages: str = "ron+eng") -> str | None:
    """OCR one page (1-based). Returns None when OCR is not available or fails."""
    if not ocr_available():
        log.info("ocr_unavailable", path=str(pdf_path), page=page_no)
        return None
    image = _render_with_pdf2image(pdf_path, page_no, dpi) or _render_with_pymupdf(pdf_path, page_no, dpi)
    if image is None:
        return None
    import pytesseract

    try:
        text = str(pytesseract.image_to_string(image, lang=languages))
        if len(text.strip()) < _MIN_OCR_CHARS:
            retry = str(pytesseract.image_to_string(_flatten_background(image), lang=languages, config="--psm 4"))
            text = max(text, retry, key=lambda t: len(t.strip()))
        return text
    except pytesseract.TesseractError as exc:
        if "+" in languages:
            log.warning("ocr_lang_fallback", languages=languages, error=str(exc))
            try:
                return str(pytesseract.image_to_string(image, lang="eng"))
            except pytesseract.TesseractError:
                return None
        return None
