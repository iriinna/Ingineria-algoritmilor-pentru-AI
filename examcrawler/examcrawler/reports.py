"""Report files: crawl failures, run summary and JSON writing helpers."""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from examcrawler.models import CrawlFailure

FAILURES_FILE = "crawl_failures.json"
RUN_SUMMARY_FILE = "run_summary.json"
MANIFEST_FILE = "download_manifest.jsonl"
DEDUP_REPORT_FILE = "dedup_report.json"
SOURCES_FILE = "sources_used.json"

UNIVERSITY_COUNTERS: tuple[str, ...] = (
    "pdfs_discovered",
    "pdfs_downloaded",
    "pdfs_skipped",
    "pdfs_extracted",
    "exercises_extracted",
    "duplicates_removed",
    "errors",
)


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def dumps(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def write_json(path: Path, data: Any) -> None:
    """Atomically write pretty JSON (UTF-8, no ASCII escaping, trailing newline)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(dumps(data), encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def write_jsonl(path: Path, rows: Iterable[Any]) -> None:
    """Atomically write one compact JSON value per line (UTF-8, no ASCII escaping)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return default


def append_failure(reports_dir: Path, adapter: str, url: str, stage: str, reason: str) -> CrawlFailure:
    failure = CrawlFailure(adapter=adapter, url=url, stage=stage, reason=reason, tried_at=now_iso())
    path = reports_dir / FAILURES_FILE
    existing = read_json(path, [])
    if not isinstance(existing, list):
        existing = []
    existing.append(failure.model_dump())
    write_json(path, existing)
    return failure


def load_failures(reports_dir: Path) -> list[CrawlFailure]:
    raw = read_json(reports_dir / FAILURES_FILE, [])
    return [CrawlFailure.model_validate(item) for item in raw] if isinstance(raw, list) else []


def update_run_summary(
    reports_dir: Path,
    stage: str,
    stage_info: dict[str, Any],
    per_university: dict[str, dict[str, Any]] | None = None,
    ignore_robots: bool | None = None,
) -> dict[str, Any]:
    """Merge one stage's results into reports/run_summary.json and return the new summary."""
    path = reports_dir / RUN_SUMMARY_FILE
    summary = read_json(path, {})
    if not isinstance(summary, dict):
        summary = {}
    summary.setdefault("stages", {})
    summary.setdefault("universities", {})
    summary["updated_at"] = now_iso()
    summary["last_stage"] = stage
    summary["stages"][stage] = stage_info
    if ignore_robots is not None:
        summary["ignore_robots"] = ignore_robots
        if ignore_robots:
            summary["robots_warning"] = "robots.txt was IGNORED for the last crawl (--ignore-robots)."
        else:
            summary.pop("robots_warning", None)
    for slug, counts in sorted((per_university or {}).items()):
        entry = summary["universities"].setdefault(slug, {key: 0 for key in UNIVERSITY_COUNTERS})
        entry.update(counts)
    write_json(path, summary)
    return summary
