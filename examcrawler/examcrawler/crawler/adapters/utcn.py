"""Technical University of Cluj-Napoca - Faculty of Automation and Computer Science."""

from __future__ import annotations

from examcrawler.crawler.base import ConfigDrivenAdapter


class UtcnAdapter(ConfigDrivenAdapter):
    """Purely YAML-driven; combined math+informatics PDFs are skipped when ambiguous."""

    slug = "utcn"
