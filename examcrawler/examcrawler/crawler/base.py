"""Adapter base classes.

``BaseAdapter`` is the Strategy interface (three discovery methods) plus the shared
``crawl()`` template method that downloads PDFs politely and incrementally.

``ConfigDrivenAdapter`` implements discovery generically from the adapter YAML
(landing pages, CSS selectors, year regex, exclude patterns). University adapters
subclass it and override hooks only where a site needs special handling.
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import ClassVar, Literal
from urllib.parse import unquote, urldefrag, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup, Tag

from examcrawler.config import AdapterConfig, ProjectPaths, Settings, SubjectMapper, load_adapter_config
from examcrawler.crawler import browser
from examcrawler.crawler.manifest import DownloadManifest
from examcrawler.http import (
    PDF_MAGIC,
    DownloadResult,
    HttpClient,
    NotAPdf,
    RetryableStatus,
    RobotsDisallowed,
    TooLarge,
    sha256_file,
)
from examcrawler.logging_setup import get_logger
from examcrawler.models import GENERAL_SUBJECT, SUBJECTS, Kind, ManifestEntry, PdfLink
from examcrawler.reports import append_failure, now_iso

log = get_logger(__name__)

_HEADING_TAGS = ["h1", "h2", "h3", "h4", "h5", "h6"]
_BLOCK_TAGS = {"li", "p", "td", "tr", "dd", "dt", "div", "section"}
_FILENAME_SAFE = re.compile(r"[^A-Za-z0-9._-]+")
ARCHIVE_SEP = "!/"
_GENERIC_NAMES = {"file", "download", "get", "view"}


@dataclass
class SourceRecord:
    """What one source (landing page, followed page, archive or configured URL) contributed."""

    url: str
    role: Literal["landing", "linked", "fallback", "direct", "archive"]
    status: str = "ok"
    reason: str | None = None
    pdf_links: int = 0
    kept_links: int = 0
    downloaded: int = 0
    unchanged: int = 0
    download_failed: int = 0

    @property
    def used(self) -> bool:
        return self.downloaded + self.unchanged > 0

    def as_dict(self) -> dict[str, object]:
        return {
            "url": self.url,
            "role": self.role,
            "status": self.status,
            "reason": self.reason,
            "used": self.used,
            "pdf_links_found": self.pdf_links,
            "pdf_links_kept": self.kept_links,
            "pdfs_downloaded": self.downloaded,
            "pdfs_unchanged": self.unchanged,
            "pdfs_failed": self.download_failed,
        }


@dataclass
class AdapterContext:
    """Everything an adapter needs from the outside world (injected, so it can be swapped out)."""

    root: Path
    settings: Settings
    paths: ProjectPaths
    http: HttpClient
    subjects: SubjectMapper
    manifest: DownloadManifest
    incremental: bool = True


@dataclass
class CrawlStats:
    adapter: str
    years: list[int] = field(default_factory=list)
    pdfs_discovered: int = 0
    pdfs_downloaded: int = 0
    pdfs_skipped: int = 0
    errors: int = 0
    unclassified_links: int = 0
    methods: dict[str, int] = field(default_factory=dict)

    def as_summary(self) -> dict[str, object]:
        return {
            "years_discovered": self.years,
            "pdfs_discovered": self.pdfs_discovered,
            "pdfs_downloaded": self.pdfs_downloaded,
            "pdfs_skipped": self.pdfs_skipped,
            "errors": self.errors,
            "unclassified_links": self.unclassified_links,
            "discovery_methods": dict(sorted(self.methods.items())),
        }


def current_year() -> int:
    return datetime.now(timezone.utc).year


class BaseAdapter(ABC):
    """Strategy interface for one (university, faculty)."""

    slug: ClassVar[str]

    def __init__(self, ctx: AdapterContext, config: AdapterConfig | None = None) -> None:
        self.ctx = ctx
        self.config = config or load_adapter_config(ctx.root, self.slug)
        self.university: str = self.config.university
        self.faculty: str | None = self.config.faculty
        self.stats = CrawlStats(adapter=self.slug)
        self.sources: dict[str, SourceRecord] = {}
        self.link_sources: dict[str, str] = {}
        self._last_failure: str | None = None
        self._archives: dict[str, bytes] = {}

    def source(self, url: str, role: Literal["landing", "linked", "fallback", "direct", "archive"]) -> SourceRecord:
        record = self.sources.get(url)
        if record is None:
            record = self.sources[url] = SourceRecord(url=url, role=role)
        return record

    def _source_for_pdf(self, pdf_url: str) -> SourceRecord | None:
        key = self.link_sources.get(pdf_url)
        return self.sources.get(key) if key is not None else None

    def sources_report(self) -> dict[str, object]:
        records = list(self.sources.values())
        return {
            "adapter": self.slug,
            "university": self.university,
            "faculty": self.faculty,
            "used": sorted(r.url for r in records if r.used),
            "not_used": sorted(r.url for r in records if not r.used),
            "sources": [r.as_dict() for r in records],
        }

    @abstractmethod
    def discover_years(self) -> list[int]:
        """Years for which the site publishes at least one classifiable PDF."""

    @abstractmethod
    def discover_subjects(self, year: int) -> list[str]:
        """Canonical subjects (math|physics|programming) available for ``year``."""

    @abstractmethod
    def discover_pdf_urls(self, year: int, subject: str, kind: Literal["subject", "results"]) -> list[str]:
        """PDF URLs for (year, subject, kind). ``subject`` may be GENERAL_SUBJECT for results."""

    def record_failure(self, url: str, stage: str, reason: str) -> None:
        self._last_failure = reason
        self.stats.errors += 1
        append_failure(self.ctx.paths.reports, self.slug, url, stage, reason)
        log.warning("crawl_failure", adapter=self.slug, url=url, stage=stage, reason=reason)

    def raw_dir(self, year: int, subject: str, kind: Kind) -> Path:
        return (
            self.ctx.paths.raw
            / self.config.university_slug
            / self.config.faculty_dir
            / str(year)
            / subject
            / kind
        )

    def crawl(self, year: int | None = None, subject: str | None = None) -> CrawlStats:
        try:
            years = self.discover_years()
        except Exception as exc:
            self.record_failure(self._first_landing(), "discover_years", repr(exc))
            return self.stats
        self.stats.years = years
        log.info("years_discovered", adapter=self.slug, years=years)
        if year is not None:
            years = [y for y in years if y == year]
            if not years:
                log.info("year_not_published", adapter=self.slug, year=year)
        for y in years:
            try:
                subjects = self.discover_subjects(y)
            except Exception as exc:
                self.record_failure(self._first_landing(), "discover_subjects", f"year={y}: {exc!r}")
                continue
            if subject is not None:
                subjects = [s for s in subjects if s == subject]
            result_subjects = [s for s in SUBJECTS if subject is None or s == subject]
            targets: list[tuple[str, Kind]] = [(s, "subject") for s in subjects]
            targets += [(s, "results") for s in result_subjects]
            targets.append((GENERAL_SUBJECT, "results"))
            for s, kind in targets:
                try:
                    urls = self.discover_pdf_urls(y, s, kind)
                except Exception as exc:
                    self.record_failure(self._first_landing(), "discover_pdf_urls", f"{y}/{s}/{kind}: {exc!r}")
                    continue
                for url in urls:
                    self.stats.pdfs_discovered += 1
                    self.fetch_pdf(url, y, s, kind)
        return self.stats

    def _first_landing(self) -> str:
        for urls in self.config.landing_pages.values():
            if urls:
                return urls[0]
        return self.config.base_urls[0] if self.config.base_urls else ""

    @staticmethod
    def filename_for(url: str) -> str:
        if ARCHIVE_SEP in url:
            name = PurePosixPath(unquote(url.split(ARCHIVE_SEP, 1)[1])).name
        else:
            path = PurePosixPath(unquote(urlsplit(url).path))
            name = path.name
            if name.lower() in _GENERIC_NAMES and path.parent.name:
                name = path.parent.name
        stem = name[:-4] if name.lower().endswith(".pdf") else name
        stem = _FILENAME_SAFE.sub("_", stem).strip("._-")
        if not stem:
            stem = "doc-" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
        return f"{stem[:120]}.pdf"

    def _destination(self, url: str, year: int, subject: str, kind: Kind) -> Path:
        directory = self.raw_dir(year, subject, kind)
        dest = directory / self.filename_for(url)
        owner = self.ctx.manifest.owner_of_path(self.ctx.paths.rel(dest))
        if owner is not None and owner != url:
            suffix = hashlib.sha1(url.encode("utf-8")).hexdigest()[:8]
            dest = directory / f"{dest.stem}-{suffix}.pdf"
        return dest

    def _unchanged_by_validators(self, url: str, previous: ManifestEntry) -> bool:
        if not (previous.etag or previous.last_modified):
            return False
        try:
            response = self.ctx.http.head(url)
        except (httpx.HTTPError, RetryableStatus, RobotsDisallowed):
            return False
        if response.status_code >= 400:
            return False
        etag = response.headers.get("etag")
        modified = response.headers.get("last-modified")
        if previous.etag and etag:
            return etag == previous.etag
        if previous.last_modified and modified:
            return modified == previous.last_modified
        return False

    def _download_archive_member(self, url: str, dest: Path) -> DownloadResult:
        archive_url, member = url.split(ARCHIVE_SEP, 1)
        data = self._archives.get(archive_url)
        if data is None:
            data = self.fetch_archive(archive_url)
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            body = zf.read(member)
        if not body.startswith(PDF_MAGIC):
            raise NotAPdf(f"{url} is not a PDF")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)
        return DownloadResult(
            url=url,
            path=dest,
            sha256=hashlib.sha256(body).hexdigest(),
            size=len(body),
            content_type="application/pdf",
            status=200,
            etag=None,
            last_modified=None,
        )

    def fetch_archive(self, url: str) -> bytes:
        """Download a .zip (robots-checked, rate-limited, size-capped) and cache it."""
        response = self.ctx.http.get(url)
        response.raise_for_status()
        data = response.content
        if len(data) > self.ctx.settings.http.max_pdf_bytes * 4:
            raise TooLarge(f"{url} exceeds the archive size cap")
        if not zipfile.is_zipfile(io.BytesIO(data)):
            raise NotAPdf(f"{url} is not a zip archive (content-type={response.headers.get('content-type')})")
        self._archives[url] = data
        return data

    def fetch_pdf(self, url: str, year: int, subject: str, kind: Kind) -> Path | None:
        manifest = self.ctx.manifest
        paths = self.ctx.paths
        source = self._source_for_pdf(url)
        previous = manifest.latest_for_url(url)
        if self.ctx.incremental and previous is not None:
            prev_path = paths.root / previous.path
            if prev_path.is_file() and sha256_file(prev_path) == previous.sha256:
                if ARCHIVE_SEP not in url and self._unchanged_by_validators(url, previous):
                    self.stats.pdfs_skipped += 1
                    if source is not None:
                        source.unchanged += 1
                    log.info("skip_unchanged", adapter=self.slug, url=url, reason="etag/last-modified")
                    return prev_path

        dest = self._destination(url, year, subject, kind)
        staging = dest.with_name(dest.name + ".staging")
        reason: str | None = None
        try:
            if ARCHIVE_SEP in url:
                result = self._download_archive_member(url, staging)
            else:
                result = self.ctx.http.download(url, staging)
        except RobotsDisallowed as exc:
            reason = f"robots: {exc}"
        except (NotAPdf, TooLarge) as exc:
            reason = str(exc)
        except RetryableStatus as exc:
            reason = f"gave up after retries: {exc}"
        except httpx.HTTPStatusError as exc:
            reason = f"HTTP {exc.response.status_code}"
        except (httpx.HTTPError, OSError, KeyError, zipfile.BadZipFile) as exc:
            reason = repr(exc)
        if reason is not None:
            self.record_failure(url, "download", reason)
            if source is not None:
                source.download_failed += 1
            return None

        existing = manifest.find_sha(self.slug, year, subject, kind, result.sha256)
        if self.ctx.incremental and existing is not None and (paths.root / existing.path).is_file():
            staging.unlink(missing_ok=True)
            final = paths.root / existing.path
            self.stats.pdfs_skipped += 1
            if source is not None:
                source.unchanged += 1
            log.info("skip_same_hash", adapter=self.slug, url=url, path=existing.path)
        else:
            staging.replace(dest)
            final = dest
            self.stats.pdfs_downloaded += 1
            if source is not None:
                source.downloaded += 1
            log.info("downloaded", adapter=self.slug, url=url, path=paths.rel(dest), size=result.size)

        manifest.append(
            ManifestEntry(
                url=url,
                path=paths.rel(final),
                sha256=result.sha256,
                size=result.size,
                content_type=result.content_type,
                http_status=result.status,
                fetched_at=now_iso(),
                adapter=self.slug,
                kind=kind,
                year=year,
                subject=subject,
                etag=result.etag,
                last_modified=result.last_modified,
                source_page=self.link_sources.get(url),
            )
        )
        return final


class ConfigDrivenAdapter(BaseAdapter):
    """Generic YAML-driven discovery: landing pages -> (optional) sub-pages -> PDF links."""

    def __init__(self, ctx: AdapterContext, config: AdapterConfig | None = None) -> None:
        super().__init__(ctx, config)
        self._catalog: list[PdfLink] | None = None
        self._year_re = re.compile(self.config.selectors.year_regex)
        self._exclude = [re.compile(p, re.IGNORECASE) for p in self.config.exclude_patterns]
        hosts = {urlsplit(u).netloc.lower() for u in self.config.base_urls}
        for urls in self.config.landing_pages.values():
            hosts.update(urlsplit(u).netloc.lower() for u in urls)
        for url in self.config.fallback_landing_pages:
            hosts.add(urlsplit(url).netloc.lower())
        self._allowed_hosts = {h for h in hosts if h}
        self._reported_unsupported: set[str] = set()
        self._download_patterns = [re.compile(p, re.IGNORECASE) for p in self.config.download_link_patterns]
        self._subject_rules = [(re.compile(r.pattern, re.IGNORECASE), r.subject) for r in self.config.subject_rules]

    def discover_years(self) -> list[int]:
        return sorted({link.year for link in self.catalog() if link.year is not None})

    def discover_subjects(self, year: int) -> list[str]:
        return sorted(
            {
                link.subject
                for link in self.catalog()
                if link.year == year and link.kind == "subject" and link.subject and link.subject != GENERAL_SUBJECT
            }
        )

    def discover_pdf_urls(self, year: int, subject: str, kind: Literal["subject", "results"]) -> list[str]:
        return [
            link.url
            for link in self.catalog()
            if link.year == year and link.subject == subject and link.kind == kind
        ]

    def candidate_pdf_url(self, href: str) -> str | None:
        """Return a downloadable PDF URL for ``href`` or None if it is not a PDF link."""
        path = urlsplit(href).path.lower()
        if path.endswith(".pdf"):
            return href
        if any(p.search(href) for p in self._download_patterns):
            return href
        return None

    def is_archive_link(self, href: str) -> bool:
        return self.config.follow_archives and urlsplit(href).path.lower().endswith(".zip")

    def skip_anchor(self, anchor: Tag, page_url: str) -> bool:
        """Return True to ignore a link (e.g. a section about another university on an aggregator)."""
        return False

    def year_path(self, url_path: str) -> str:
        """URL path used for year detection; override to strip numeric article ids."""
        return url_path

    def is_unsupported_link(self, href: str) -> str | None:
        """Return a reason if ``href`` points at content this adapter cannot crawl."""
        host = urlsplit(href).netloc.lower()
        if host in {"drive.google.com", "docs.google.com"} and "/folders/" in href:
            return "Google Drive folder links are not crawlable without the Drive API"
        return None

    def fetch_page(self, url: str) -> tuple[str, str] | None:
        """Fetch a landing page. Returns (html, method).

        Default order: static HTML, then Playwright if the static page has no links.
        With ``requires_js: true``: Playwright first; static HTML only if Playwright is unavailable.
        """
        html: str | None = None
        static_error: str | None = None
        js_allowed = self.ctx.settings.crawl.js_fallback
        if self.config.requires_js and js_allowed and browser.playwright_available() and self.ctx.http.allowed(url):
            rendered = browser.render_html(url, self.ctx.settings.http.user_agent)
            if rendered is not None:
                self._count_method("playwright")
                log.info("page_fetched", adapter=self.slug, url=url, method="playwright")
                return rendered, "playwright"
        try:
            response = self.ctx.http.get(url)
            if response.status_code == 200:
                html = response.text
            else:
                static_error = f"HTTP {response.status_code}"
        except RobotsDisallowed as exc:
            self.record_failure(url, "discover", f"robots: {exc}")
            return None
        except (httpx.HTTPError, RetryableStatus) as exc:
            static_error = repr(exc)
        if html is not None and self._has_links(html):
            self._count_method("static")
            log.info("page_fetched", adapter=self.slug, url=url, method="static")
            return html, "static"

        if js_allowed and not self.config.requires_js and self.ctx.http.allowed(url):
            rendered = browser.render_html(url, self.ctx.settings.http.user_agent)
            if rendered is not None:
                self._count_method("playwright")
                log.info("page_fetched", adapter=self.slug, url=url, method="playwright")
                return rendered, "playwright"

        if html is not None:
            self._count_method("static")
            log.info("page_fetched", adapter=self.slug, url=url, method="static", note="no links found")
            return html, "static"
        self.record_failure(url, "discover", static_error or "page could not be fetched (static and browser)")
        return None

    def _count_method(self, method: str) -> None:
        self.stats.methods[method] = self.stats.methods.get(method, 0) + 1

    @staticmethod
    def _has_links(html: str) -> bool:
        return "<a " in html.lower() and "href" in html.lower()

    def _excluded(self, *values: str) -> bool:
        return any(p.search(v) for p in self._exclude for v in values if v)

    def _find_year(self, contexts: Iterable[str]) -> int | None:
        upper = current_year() + 1
        for context in contexts:
            if not context:
                continue
            for match in self._year_re.finditer(context):
                year = int(match.group(1))
                if 1990 <= year <= upper:
                    return year
        return None

    def _find_subject(self, contexts: Iterable[str]) -> str | None:
        for context in contexts:
            subject = self.ctx.subjects.canonicalize(context)
            if subject is not None:
                return subject
        return None

    def _rule_subject(self, contexts: Iterable[str]) -> str | None:
        for context in contexts:
            folded = unquote(context or "")
            for pattern, subject in self._subject_rules:
                if pattern.search(folded):
                    return subject
        return None

    def _is_results(self, *values: str) -> bool:
        keywords = [k.lower() for k in self.config.results_keywords]
        return any(k in v.lower() for k in keywords for v in values if v)

    @staticmethod
    def _text(tag: Tag | None) -> str:
        if tag is None:
            return ""
        return " ".join(tag.get_text(" ", strip=True).split())

    def _block_text(self, anchor: Tag) -> str:
        parent = anchor.parent
        while parent is not None and isinstance(parent, Tag) and parent.name not in _BLOCK_TAGS:
            parent = parent.parent
        if isinstance(parent, Tag):
            text = self._text(parent)
            return text[:300]
        return ""

    def _heading_text(self, anchor: Tag) -> str:
        heading = anchor.find_previous(_HEADING_TAGS)
        return self._text(heading if isinstance(heading, Tag) else None)

    def _select(self, soup: BeautifulSoup, selector: str | None) -> list[Tag]:
        if not selector:
            return []
        try:
            return [t for t in soup.select(selector) if isinstance(t, Tag)]
        except Exception as exc:
            log.warning("bad_selector", adapter=self.slug, selector=selector, error=str(exc))
            return []

    def catalog(self) -> list[PdfLink]:
        """All classifiable PDF links on the site (cached per adapter instance, deterministic order).

        Order: configured ``direct_pdfs``, then landing pages (and the pages they link to), then
        ``fallback_landing_pages``. A fallback link is kept only if no earlier source already
        provides that (year, subject, kind).
        """
        if self._catalog is not None:
            return self._catalog

        found: dict[str, PdfLink] = {}
        for direct in self.config.direct_pdfs:
            if self._excluded(direct.url):
                continue
            record = self.source(direct.url, "direct")
            record.pdf_links += 1
            record.kept_links += 1
            self.link_sources.setdefault(direct.url, direct.url)
            found.setdefault(
                direct.url,
                PdfLink(
                    url=direct.url,
                    text=direct.label,
                    year=direct.year,
                    subject=direct.subject,
                    kind=direct.kind,
                    found_on="direct",
                    method="direct",
                ),
            )

        queue: list[tuple[str, int, str, str]] = []
        for key in sorted(self.config.landing_pages, key=lambda k: (k != "subjects", k != "results", k)):
            origin = "results" if key == "results" else "subject"
            for url in self.config.landing_pages[key]:
                queue.append((url, 0, origin, "landing"))
        seen: set[str] = set()
        pages = self._crawl_pages(queue, seen, found)

        if self.config.fallback_landing_pages:
            covered = {(link.year, link.subject, link.kind) for link in found.values()}
            fallback_found: dict[str, PdfLink] = {}
            fallback_queue = [(url, 0, "subject", "fallback") for url in self.config.fallback_landing_pages]
            pages += self._crawl_pages(fallback_queue, seen, fallback_found, pages_used=pages)
            for url, link in fallback_found.items():
                if url in found:
                    continue
                if (link.year, link.subject, link.kind) in covered:
                    fallback_source = self._source_for_pdf(url)
                    if fallback_source is not None:
                        fallback_source.kept_links -= 1
                    self.link_sources.pop(url, None)
                    log.info("fallback_link_not_needed", adapter=self.slug, url=url, year=link.year, subject=link.subject)
                    continue
                found[url] = link

        self._catalog = list(found.values())
        if not self._catalog:
            self.record_failure(self._first_landing(), "discover", "no classifiable PDF links found")
        log.info(
            "catalog_built",
            adapter=self.slug,
            pages=pages,
            pdfs=len(self._catalog),
            unclassified=self.stats.unclassified_links,
        )
        return self._catalog

    def _crawl_pages(
        self,
        queue: list[tuple[str, int, str, str]],
        seen: set[str],
        found: dict[str, PdfLink],
        pages_used: int = 0,
    ) -> int:
        """Breadth-first over (url, depth, origin, role); classified links go into ``found``."""
        max_pages = self.ctx.settings.crawl.max_pages_per_adapter
        max_depth = self.ctx.settings.crawl.max_depth
        pages = 0
        sel = self.config.selectors

        while queue:
            url, depth, origin, role = queue.pop(0)
            url = urldefrag(url)[0]
            if url in seen:
                continue
            seen.add(url)
            record = self.source(url, role)  # type: ignore[arg-type]
            if pages_used + pages >= max_pages:
                record.status, record.reason = "budget", "max_pages_per_adapter reached"
                log.info("page_budget_exhausted", adapter=self.slug, skipped=url)
                continue
            pages += 1
            self._last_failure = None
            page = self.fetch_page(url)
            if page is None:
                reason = self._last_failure or "page could not be fetched"
                record.status = "robots" if reason.startswith("robots") else "failed"
                record.reason = reason
                continue
            html, method = page
            soup = BeautifulSoup(html, "lxml")
            page_title = self._text(soup.title)
            page_path = unquote(urlsplit(url).path)
            child_role = "fallback" if role == "fallback" else "linked"

            results_anchors = {id(a) for a in self._select(soup, sel.results_links)}
            pdf_selected = {id(a) for a in self._select(soup, sel.pdf_links)}
            follow = {id(a) for a in self._select(soup, sel.year_links)} | {
                id(a) for a in self._select(soup, sel.subject_links)
            }

            for anchor in soup.find_all("a", href=True):
                if not isinstance(anchor, Tag):
                    continue
                href_raw = str(anchor.get("href", "")).strip()
                if not href_raw or href_raw.startswith(("mailto:", "javascript:", "tel:")):
                    continue
                href = urldefrag(urljoin(url, href_raw))[0]
                text = self._text(anchor)
                title = str(anchor.get("title", ""))
                if self._excluded(href, text) or self.skip_anchor(anchor, url):
                    continue

                unsupported = self.is_unsupported_link(href)
                if unsupported:
                    if href not in self._reported_unsupported:
                        self._reported_unsupported.add(href)
                        self.record_failure(href, "discover", unsupported)
                    continue

                if self.is_archive_link(href):
                    self._expand_archive(anchor, href, text, title, page_title, page_path, origin, url, found)
                    continue

                pdf_url = self.candidate_pdf_url(href)
                if pdf_url is None and id(anchor) in pdf_selected:
                    pdf_url = href
                if pdf_url is not None:
                    record.pdf_links += 1
                    link = self._classify(
                        anchor, pdf_url, text, title, page_title, page_path, origin, id(anchor) in results_anchors, url
                    )
                    if link is None:
                        self.stats.unclassified_links += 1
                        log.debug("unclassified_pdf", adapter=self.slug, url=pdf_url, text=text)
                        continue
                    if link.url not in found:
                        found[link.url] = link.model_copy(update={"method": method})
                        self.link_sources[link.url] = url
                        record.kept_links += 1
                    continue

                if depth < max_depth and (id(anchor) in follow or id(anchor) in results_anchors):
                    if urlsplit(href).netloc.lower() in self._allowed_hosts and href not in seen:
                        next_origin = "results" if id(anchor) in results_anchors else origin
                        queue.append((href, depth + 1, next_origin, child_role))
        return pages

    def _expand_archive(
        self,
        anchor: Tag,
        href: str,
        text: str,
        title: str,
        page_title: str,
        page_path: str,
        origin: str,
        page_url: str,
        found: dict[str, PdfLink],
    ) -> None:
        """Download a linked .zip once and classify every PDF inside it."""
        record = self.source(href, "archive")
        if href in self._archives or record.status != "ok" or record.pdf_links:
            return
        self._last_failure = None
        try:
            data = self.fetch_archive(href)
        except RobotsDisallowed as exc:
            record.status, record.reason = "robots", f"robots: {exc}"
            self.record_failure(href, "discover", record.reason)
            return
        except (httpx.HTTPError, RetryableStatus, NotAPdf, TooLarge) as exc:
            record.status, record.reason = "failed", str(exc) or repr(exc)
            self.record_failure(href, "discover", record.reason)
            return
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            members = sorted(n for n in zf.namelist() if n.lower().endswith(".pdf") and not n.startswith("__MACOSX"))
        for member in members:
            member_url = f"{href}{ARCHIVE_SEP}{member}"
            record.pdf_links += 1
            if self._excluded(member_url):
                continue
            link = self._classify(anchor, member_url, text, title, page_title, page_path, origin, False, page_url)
            if link is None:
                self.stats.unclassified_links += 1
                continue
            if member_url not in found:
                found[member_url] = link.model_copy(update={"method": "archive"})
                self.link_sources[member_url] = href
                record.kept_links += 1

    def _classify(
        self,
        anchor: Tag,
        pdf_url: str,
        text: str,
        title: str,
        page_title: str,
        page_path: str,
        origin: str,
        matched_results_selector: bool,
        page_url: str,
    ) -> PdfLink | None:
        url_path = unquote(urlsplit(pdf_url).path)
        filename = PurePosixPath(url_path).name
        block = self._block_text(anchor)
        heading = self._heading_text(anchor)

        year = self._find_year([text, title, filename, self.year_path(url_path), block, heading, page_title, page_path])
        if year is None:
            return None
        subject = self._rule_subject([pdf_url, text, title, heading, block]) or self._find_subject(
            [text, title, filename, block, heading, page_title, page_path]
        )

        kind: Kind = "subject"
        if matched_results_selector or self._is_results(text, title, filename):
            kind = "results"
        elif origin == "results" and subject is None:
            kind = "results"

        if kind == "subject" and subject is None:
            return None
        if kind == "results" and subject is None:
            subject = GENERAL_SUBJECT
        return PdfLink(url=pdf_url, text=text, year=year, subject=subject, kind=kind, found_on=page_url)
