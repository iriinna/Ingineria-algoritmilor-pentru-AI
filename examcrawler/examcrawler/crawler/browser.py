"""Optional Playwright (headless Chromium) fallback for JS-rendered landing pages."""

from __future__ import annotations

import importlib.util

from examcrawler.logging_setup import get_logger

log = get_logger(__name__)


def playwright_available() -> bool:
    return importlib.util.find_spec("playwright") is not None


def render_html(url: str, user_agent: str, timeout_ms: int = 30_000) -> str | None:
    """Render ``url`` in headless Chromium and return the final DOM, or None if unavailable/failed."""
    if not playwright_available():
        log.info("playwright_unavailable", url=url)
        return None
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                context = browser.new_context(user_agent=user_agent, locale="ro-RO")
                page = context.new_page()
                page.goto(url, wait_until="networkidle", timeout=timeout_ms)
                html = page.content()
            finally:
                browser.close()
        return html
    except PlaywrightError as exc:
        log.warning("playwright_failed", url=url, error=str(exc))
        return None
    except Exception as exc:
        log.warning("playwright_failed", url=url, error=repr(exc))
        return None
