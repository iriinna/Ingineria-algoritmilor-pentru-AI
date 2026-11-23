from __future__ import annotations

import re
from urllib.parse import urlsplit

from examcrawler.crawler.base import ConfigDrivenAdapter

_DRIVE_FILE = re.compile(r"/file/d/([A-Za-z0-9_-]{10,})")


class UnibucAdapter(ConfigDrivenAdapter):
    slug = "unibuc"

    def candidate_pdf_url(self, href: str) -> str | None:
        parts = urlsplit(href)
        if parts.netloc.lower() == "drive.google.com":
            match = _DRIVE_FILE.search(parts.path)
            if match:
                return f"https://drive.google.com/uc?export=download&id={match.group(1)}"
        return super().candidate_pdf_url(href)
