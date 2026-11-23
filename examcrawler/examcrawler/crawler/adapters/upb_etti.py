"""Politehnica Bucharest - Faculty of Electronics, Telecommunications and IT (ETTI)."""

from __future__ import annotations

from urllib.parse import urlsplit

from examcrawler.crawler.base import ConfigDrivenAdapter


class UpbEttiAdapter(ConfigDrivenAdapter):
    """ETTI pages plus the central admitere.pub.ro archive, ignoring other faculties' files."""

    slug = "upb_etti"
    other_faculties: tuple[str, ...] = ("acs", "energetica", "mecanica", "transporturi", "chimie", "fiir", "faima")

    def candidate_pdf_url(self, href: str) -> str | None:
        path = urlsplit(href).path.lower()
        if any(f"/{name}" in path or f"_{name}" in path for name in self.other_faculties):
            return None
        return super().candidate_pdf_url(href)
