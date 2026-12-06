"""Append-only download manifest (reports/download_manifest.jsonl)."""

from __future__ import annotations

import json
from pathlib import Path

from examcrawler.models import ManifestEntry


class DownloadManifest:
    """In-memory view of the JSONL manifest; every append is flushed to disk immediately."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.entries: list[ManifestEntry] = []
        if path.is_file():
            with path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        self.entries.append(ManifestEntry.model_validate_json(line))
                    except ValueError:
                        continue

    def append(self, entry: ManifestEntry) -> bool:
        """Append unless an identical (url, path, sha256) record already exists. Returns True if written."""
        for existing in self.entries:
            if (existing.url, existing.path, existing.sha256) == (entry.url, entry.path, entry.sha256):
                return False
        self.entries.append(entry)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(entry.model_dump(), ensure_ascii=False) + "\n")
        return True

    def latest_for_url(self, url: str) -> ManifestEntry | None:
        for entry in reversed(self.entries):
            if entry.url == url:
                return entry
        return None

    def find_sha(self, adapter: str, year: int, subject: str, kind: str, sha256: str) -> ManifestEntry | None:
        for entry in self.entries:
            if (entry.adapter, entry.year, entry.subject, entry.kind, entry.sha256) == (
                adapter,
                year,
                subject,
                kind,
                sha256,
            ):
                return entry
        return None

    def owner_of_path(self, path: str) -> str | None:
        """URL that most recently wrote ``path``, if any."""
        for entry in reversed(self.entries):
            if entry.path == path:
                return entry.url
        return None

    def urls_for_path(self, path: str) -> list[str]:
        return sorted({entry.url for entry in self.entries if entry.path == path})

    def source_pages_for_path(self, path: str) -> list[str]:
        return sorted({entry.source_page for entry in self.entries if entry.path == path and entry.source_page})

    def fetched_at_for_path(self, path: str) -> str | None:
        stamps = [entry.fetched_at for entry in self.entries if entry.path == path]
        return max(stamps) if stamps else None
