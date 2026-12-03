"""Centralized, polite HTTP: per-host sessions, rate limiting, robots.txt, retries."""

from __future__ import annotations

import hashlib
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from tenacity import (
    RetryCallState,
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from examcrawler.config import HttpSettings
from examcrawler.logging_setup import get_logger

log = get_logger(__name__)

ROBOTS_AGENT = "examcrawler"
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
PDF_MAGIC = b"%PDF"


class RobotsDisallowed(Exception):
    """Raised when robots.txt forbids fetching a URL."""


class RetryableStatus(Exception):
    """Raised internally for HTTP statuses that should be retried (429/5xx)."""

    def __init__(self, response: httpx.Response) -> None:
        super().__init__(f"HTTP {response.status_code} for {response.request.url}")
        self.response = response


class NotAPdf(Exception):
    """Raised when a downloaded resource is not a PDF."""


class TooLarge(Exception):
    """Raised when a download exceeds the configured size limit."""


@dataclass(frozen=True)
class DownloadResult:
    url: str
    path: Path
    sha256: str
    size: int
    content_type: str | None
    status: int
    etag: str | None
    last_modified: str | None


def host_key(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc.lower()}"


class HttpClient:
    """One httpx.Client per host with connection pooling, rate limiting, robots and retries."""

    def __init__(
        self,
        settings: HttpSettings,
        *,
        ignore_robots: bool = False,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings
        self.respect_robots = settings.respect_robots and not ignore_robots
        self._sleep = sleep
        self._clock = clock
        self._clients: dict[str, httpx.Client] = {}
        self._last_request: dict[str, float] = {}
        self._robots: dict[str, RobotFileParser | None] = {}
        self._crawl_delay: dict[str, float] = {}
        self._lock = threading.Lock()

    def __enter__(self) -> "HttpClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        for client in self._clients.values():
            client.close()
        self._clients.clear()

    @property
    def headers(self) -> dict[str, str]:
        return {
            "User-Agent": self.settings.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/pdf;q=0.9,*/*;q=0.8",
            "Accept-Language": "ro-RO,ro;q=0.9,en-US;q=0.8,en;q=0.7",
        }

    def _client(self, url: str) -> httpx.Client:
        key = host_key(url)
        with self._lock:
            client = self._clients.get(key)
            if client is None:
                timeout = httpx.Timeout(
                    connect=self.settings.connect_timeout,
                    read=self.settings.read_timeout,
                    write=self.settings.read_timeout,
                    pool=self.settings.connect_timeout,
                )
                client = httpx.Client(
                    headers=self.headers,
                    timeout=timeout,
                    follow_redirects=True,
                    limits=httpx.Limits(max_connections=4, max_keepalive_connections=2),
                )
                self._clients[key] = client
            return client

    def _wait_turn(self, url: str) -> None:
        key = host_key(url)
        delay = max(self.settings.rate_limit_seconds, self._crawl_delay.get(key, 0.0))
        last = self._last_request.get(key)
        if last is not None:
            remaining = delay - (self._clock() - last)
            if remaining > 0:
                self._sleep(remaining)
        self._last_request[key] = self._clock()

    def _load_robots(self, url: str) -> RobotFileParser | None:
        key = host_key(url)
        if key in self._robots:
            return self._robots[key]
        robots_url = f"{key}/robots.txt"
        parser: RobotFileParser | None = RobotFileParser(robots_url)
        try:
            response = self._send("GET", robots_url)
        except RetryableStatus as exc:
            # 429/5xx even after retries: the server is erroring, so treat the host as fully
            # disallowed (RFC 9309 §2.3.1.4), not as having no robots.txt.
            log.warning("robots_server_error", url=robots_url, error=str(exc))
            assert parser is not None
            parser.disallow_all = True  # type: ignore[attr-defined]
            self._robots[key] = parser
            return parser
        except httpx.HTTPError as exc:
            log.warning("robots_unreachable", url=robots_url, error=str(exc))
            self._robots[key] = None
            return None
        assert parser is not None
        if response.status_code in (401, 403):
            parser.disallow_all = True  # type: ignore[attr-defined]
        elif 400 <= response.status_code < 500:
            parser.allow_all = True  # type: ignore[attr-defined]
        elif response.status_code >= 500:
            parser.disallow_all = True  # type: ignore[attr-defined]
        else:
            parser.parse(response.text.splitlines())
            delay = parser.crawl_delay(ROBOTS_AGENT)
            if delay is not None:
                self._crawl_delay[key] = float(delay)
        self._robots[key] = parser
        log.info("robots_loaded", url=robots_url, status=response.status_code)
        return parser

    def allowed(self, url: str) -> bool:
        if not self.respect_robots:
            return True
        parser = self._load_robots(url)
        if parser is None:
            return True
        return parser.can_fetch(ROBOTS_AGENT, url) and parser.can_fetch(self.settings.user_agent, url)

    def _retrying(self) -> Retrying:
        def _log_retry(state: RetryCallState) -> None:
            exc = state.outcome.exception() if state.outcome else None
            log.warning("http_retry", attempt=state.attempt_number, error=str(exc))

        return Retrying(
            stop=stop_after_attempt(self.settings.max_retries),
            wait=wait_exponential_jitter(initial=1.0, max=30.0, jitter=1.0),
            retry=retry_if_exception_type((httpx.TimeoutException, httpx.TransportError, RetryableStatus)),
            sleep=self._sleep,
            before_sleep=_log_retry,
            reraise=True,
        )

    def _send(self, method: str, url: str) -> httpx.Response:
        client = self._client(url)
        for attempt in self._retrying():
            with attempt:
                self._wait_turn(url)
                response = client.request(method, url)
                if response.status_code in RETRY_STATUSES:
                    raise RetryableStatus(response)
                return response
        raise RuntimeError("unreachable")  # pragma: no cover

    def request(self, method: str, url: str) -> httpx.Response:
        if not self.allowed(url):
            raise RobotsDisallowed(f"robots.txt disallows {url}")
        return self._send(method, url)

    def get(self, url: str) -> httpx.Response:
        return self.request("GET", url)

    def head(self, url: str) -> httpx.Response:
        return self.request("HEAD", url)

    def download(self, url: str, dest: Path) -> DownloadResult:
        """Stream a PDF to ``dest`` (written atomically via a .part file)."""
        if not self.allowed(url):
            raise RobotsDisallowed(f"robots.txt disallows {url}")
        client = self._client(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        for attempt in self._retrying():
            with attempt:
                self._wait_turn(url)
                with client.stream("GET", url) as response:
                    if response.status_code in RETRY_STATUSES:
                        raise RetryableStatus(response)
                    response.raise_for_status()
                    digest = hashlib.sha256()
                    size = 0
                    head = b""
                    try:
                        with tmp.open("wb") as fh:
                            for chunk in response.iter_bytes():
                                if len(head) < 8:
                                    head += chunk[: 8 - len(head)]
                                size += len(chunk)
                                if size > self.settings.max_pdf_bytes:
                                    raise TooLarge(f"{url} exceeds {self.settings.max_pdf_bytes} bytes")
                                digest.update(chunk)
                                fh.write(chunk)
                    except BaseException:
                        tmp.unlink(missing_ok=True)
                        raise
                    if not head.startswith(PDF_MAGIC):
                        tmp.unlink(missing_ok=True)
                        raise NotAPdf(f"{url} did not return a PDF (content-type={response.headers.get('content-type')})")
                    tmp.replace(dest)
                    return DownloadResult(
                        url=url,
                        path=dest,
                        sha256=digest.hexdigest(),
                        size=size,
                        content_type=response.headers.get("content-type"),
                        status=response.status_code,
                        etag=response.headers.get("etag"),
                        last_modified=response.headers.get("last-modified"),
                    )
        raise RuntimeError("unreachable")  # pragma: no cover


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()
