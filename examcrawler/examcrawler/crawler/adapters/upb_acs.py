"""Politehnica Bucharest - Faculty of Automatic Control and Computers (ACS)."""

from __future__ import annotations

from urllib.parse import urlsplit

from examcrawler.crawler.base import ConfigDrivenAdapter


class UpbAcsAdapter(ConfigDrivenAdapter):
    """ACS pages plus the central admitere.pub.ro archive.

    The central archive also lists other UPB faculties; links whose path names a different
    faculty abbreviation are ignored so ACS only collects common or ACS-specific tests.
    """

    slug = "upb_acs"
    other_faculties: tuple[str, ...] = ("etti", "energetica", "mecanica", "transporturi", "chimie", "fiir", "faima")

    def candidate_pdf_url(self, href: str) -> str | None:
        path = urlsplit(href).path.lower()
        if any(f"/{name}" in path or f"_{name}" in path for name in self.other_faculties):
            return None
        return super().candidate_pdf_url(href)
