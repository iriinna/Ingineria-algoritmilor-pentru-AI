"""Import PDFs (or .zip archives of PDFs) that were downloaded by hand.

Used for sources the crawler must not fetch itself (robots.txt disallows them, a login is
needed, ...). Files are classified like crawled links: year from the adapter's ``year_regex`` and
subject from its ``subject_rules`` / the subject map, both applied to the file name (and the
archive name). ``--year`` / ``--subject`` override the guess. Each file is copied into
``data/raw/`` and recorded in the manifest with ``url = manual:<file>[!/<member>]`` and
``source_page = manual``, so ``extract`` and ``build-dataset`` pick it up unchanged.
``kind="solution"`` is for answer sheets and solutions, which ``exclude_patterns`` ("barem")
would otherwise reject.
"""

from __future__ import annotations

import hashlib
import io
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from examcrawler.crawler.base import ARCHIVE_SEP, ConfigDrivenAdapter
from examcrawler.http import PDF_MAGIC
from examcrawler.models import Kind, ManifestEntry
from examcrawler.reports import now_iso


@dataclass
class ImportOutcome:
    imported: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)


def _members(path: Path) -> list[tuple[str, str, bytes]]:
    """(manual url, name used for classification, bytes) for a PDF or every PDF in a zip."""
    if zipfile.is_zipfile(path):
        out: list[tuple[str, str, bytes]] = []
        with zipfile.ZipFile(path) as zf:
            for member in sorted(zf.namelist()):
                if member.lower().endswith(".pdf") and not member.startswith("__MACOSX"):
                    out.append((f"manual:{path.name}{ARCHIVE_SEP}{member}", f"{path.name}/{member}", zf.read(member)))
        return out
    return [(f"manual:{path.name}", path.name, path.read_bytes())]


def import_files(
    adapter: ConfigDrivenAdapter,
    files: list[Path],
    year: int | None = None,
    subject: str | None = None,
    kind: Kind = "subject",
) -> ImportOutcome:
    ctx = adapter.ctx
    outcome = ImportOutcome()
    for path in files:
        for url, name, body in _members(path):
            if not body.startswith(PDF_MAGIC):
                outcome.skipped[url] = "not a PDF"
                continue
            if kind != "solution" and adapter._excluded(name):
                outcome.skipped[url] = "matches exclude_patterns"
                continue
            y = year if year is not None else adapter._find_year([name])
            s = subject or adapter._rule_subject([name]) or adapter._find_subject([name, *Path(name).parts])
            if y is None or s is None:
                outcome.skipped[url] = f"could not classify (year={y}, subject={s}); pass --year/--subject"
                continue
            sha = hashlib.sha256(body).hexdigest()
            existing = ctx.manifest.find_sha(adapter.slug, y, s, kind, sha)
            if existing is not None and (ctx.paths.root / existing.path).is_file():
                outcome.unchanged.append(existing.path)
                continue
            dest = adapter._destination(url, y, s, kind)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(body)
            ctx.manifest.append(
                ManifestEntry(
                    url=url,
                    path=ctx.paths.rel(dest),
                    sha256=sha,
                    size=len(body),
                    content_type="application/pdf",
                    http_status=200,
                    fetched_at=now_iso(),
                    adapter=adapter.slug,
                    kind=kind,
                    year=y,
                    subject=s,
                    source_page="manual",
                )
            )
            outcome.imported.append(ctx.paths.rel(dest))
    return outcome


def zip_bytes(files: dict[str, bytes]) -> bytes:
    """Build an in-memory zip archive."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name, body in files.items():
            zf.writestr(name, body)
    return buffer.getvalue()
