"""Politehnica Bucharest - common admission tests (physics.pub.ro, admiterepoli.com, mateinfo.ro)."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from bs4 import Tag

from examcrawler.crawler.base import ConfigDrivenAdapter

_UB_SECTION = re.compile(r"MateInfoUB", re.IGNORECASE)
_ARTICLE_ID = re.compile(r"/\d{3,5}-")


class UpbAdapter(ConfigDrivenAdapter):
    slug = "upb"

    def skip_anchor(self, anchor: Tag, page_url: str) -> bool:
        if urlsplit(page_url).netloc.lower().endswith("admiterepoli.com"):
            return anchor.find_previous(string=_UB_SECTION) is not None
        return False

    def year_path(self, url_path: str) -> str:
        return _ARTICLE_ID.sub("/", url_path)
