"""Typer CLI: crawl, extract, build-dataset, pipeline, validate, list-adapters."""

from __future__ import annotations

import sys
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path
from typing import Any, Optional

import typer
import yaml

from examcrawler.config import (
    ProjectPaths,
    Settings,
    SubjectMapper,
    find_project_root,
    load_adapter_config,
    load_settings,
    load_subject_map,
)
from examcrawler.logging_setup import get_logger, setup_logging
from examcrawler.reports import MANIFEST_FILE, SOURCES_FILE, now_iso, read_json, update_run_summary, write_json

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except (AttributeError, ValueError):
        pass

app = typer.Typer(add_completion=False, no_args_is_help=True, help="University exam subject crawler & dataset pipeline.")
log = get_logger("examcrawler.cli")

ROBOTS_WARNING = (
    "WARNING: --ignore-robots is set. robots.txt rules will NOT be honoured. "
    "Make sure you have permission from the site operators."
)


class SubjectChoice(str, Enum):
    math = "math"
    physics = "physics"
    programming = "programming"


class ImportSubject(str, Enum):
    math = "math"
    physics = "physics"
    programming = "programming"
    general = "_general"


class ImportKind(str, Enum):
    subject = "subject"
    solution = "solution"


@dataclass
class Runtime:
    root: Path
    settings: Settings
    paths: ProjectPaths
    subjects: SubjectMapper
    log_file: Path


def _runtime(stage: str) -> Runtime:
    root = find_project_root()
    settings = load_settings(root)
    paths = ProjectPaths.from_settings(root, settings)
    paths.ensure()
    log_file = setup_logging(stage, paths.logs)
    return Runtime(root, settings, paths, load_subject_map(root), log_file)


def run_crawl(
    rt: Runtime,
    university: str,
    year: int | None,
    subject: str | None,
    incremental: bool,
    ignore_robots: bool,
) -> dict[str, Any]:
    from examcrawler.crawler.base import AdapterContext
    from examcrawler.crawler.manifest import DownloadManifest
    from examcrawler.crawler.registry import create_adapter, resolve_slugs
    from examcrawler.http import HttpClient

    if ignore_robots:
        typer.echo(ROBOTS_WARNING, err=True)
        log.warning("robots_ignored")
    started = now_iso()
    slugs = resolve_slugs(university)
    per_university: dict[str, dict[str, Any]] = {}
    sources: dict[str, dict[str, Any]] = {}
    with HttpClient(rt.settings.http, ignore_robots=ignore_robots) as http:
        ctx = AdapterContext(
            root=rt.root,
            settings=rt.settings,
            paths=rt.paths,
            http=http,
            subjects=rt.subjects,
            manifest=DownloadManifest(rt.paths.reports / MANIFEST_FILE),
            incremental=incremental,
        )
        for slug in slugs:
            log.info("crawl_start", adapter=slug)
            try:
                adapter = create_adapter(slug, ctx)
                stats = adapter.crawl(year=year, subject=subject)
                per_university[slug] = stats.as_summary()
                sources[slug] = adapter.sources_report()
            except Exception as exc:
                from examcrawler.reports import append_failure

                append_failure(rt.paths.reports, slug, "", "crawl", repr(exc))
                log.error("crawl_adapter_crashed", adapter=slug, error=repr(exc))
                per_university[slug] = {"errors": 1, "fatal": repr(exc)}
            log.info("crawl_done", adapter=slug, **{k: v for k, v in per_university[slug].items() if k != "fatal"})
    write_sources_report(rt, sources)
    update_run_summary(
        rt.paths.reports,
        "crawl",
        {
            "started_at": started,
            "finished_at": now_iso(),
            "log_file": rt.paths.rel(rt.log_file),
            "universities": slugs,
            "year": year,
            "subject": subject,
            "incremental": incremental,
            "ignore_robots": ignore_robots,
        },
        per_university,
        ignore_robots=ignore_robots,
    )
    return per_university


def write_sources_report(rt: Runtime, sources: dict[str, dict[str, Any]]) -> None:
    """Merge this run's per-adapter source usage into reports/sources_used.json."""
    path = rt.paths.reports / SOURCES_FILE
    previous = read_json(path, {}) or {}
    adapters = dict(previous.get("adapters", {}))
    for slug, report in sources.items():
        adapters[slug] = {**report, "crawled_at": now_iso()}
    write_json(path, {"updated_at": now_iso(), "adapters": dict(sorted(adapters.items()))})


def print_sources(sources: dict[str, dict[str, Any]]) -> None:
    for slug, report in sorted(sources.items()):
        typer.echo(f"[{slug}] sources used:")
        rows = [r for r in report.get("sources", []) if r.get("used")]
        for r in rows:
            typer.echo(f"  + {r['url']}  ({r['role']}, {r['pdfs_downloaded']} new, {r['pdfs_unchanged']} unchanged)")
        if not rows:
            typer.echo("  (none)")
        unused = [r for r in report.get("sources", []) if not r.get("used") and r["role"] != "linked"]
        unused += [r for r in report.get("sources", []) if not r.get("used") and r["role"] == "linked" and r["status"] != "ok"]
        for r in unused:
            why = r.get("reason") or (
                "no new PDFs needed (fallback)" if r["role"] == "fallback" and r["pdf_links_found"] else
                f"{r['pdf_links_found']} PDF links, {r['pdf_links_kept']} kept, {r['pdfs_failed']} failed"
            )
            typer.echo(f"  - {r['url']}  [{r['status']}] {why}")


def run_extract(rt: Runtime, path: Path | None, force: bool = False) -> dict[str, Any]:
    from examcrawler.config import load_all_adapter_configs
    from examcrawler.extract.pdf import extract_all

    started = now_iso()
    paths = rt.paths
    raw_dir = path
    if path is not None and (path / "raw").is_dir():
        # A DATA_DIR of its own: read its raw/ and write its extracted/, not the configured ones.
        paths = replace(rt.paths, data=path, raw=path / "raw", extracted=path / "extracted", dataset=path / "dataset")
        raw_dir = paths.raw
    elif path is not None and not path.resolve().is_relative_to(rt.paths.raw.resolve()):
        raise typer.BadParameter(
            f"{path} is neither a data directory with a raw/ folder nor inside {rt.paths.raw}", param_hint="--path"
        )
    stats = extract_all(paths, rt.settings.extraction, raw_dir=raw_dir, force=force)
    by_dirs = {f"{c.university_slug}/{c.faculty_dir}": slug for slug, c in load_all_adapter_configs(rt.root).items()}
    per_university = {by_dirs.get(group, group): {"pdfs_extracted": count} for group, count in stats.per_group.items()}
    info = {
        "started_at": started,
        "finished_at": now_iso(),
        "log_file": rt.paths.rel(rt.log_file),
        "processed": stats.processed,
        "skipped_unchanged": stats.skipped,
        "failed": stats.failed,
        "ocr_pages": stats.ocr_pages,
    }
    update_run_summary(rt.paths.reports, "extract", info, per_university)
    return info


def run_build(rt: Runtime, threshold: float | None) -> dict[str, Any]:
    from examcrawler.dataset.builder import build_dataset

    started = now_iso()
    stats = build_dataset(rt.paths, rt.settings, threshold)
    info = {
        "started_at": started,
        "finished_at": now_iso(),
        "log_file": rt.paths.rel(rt.log_file),
        "documents": stats.documents,
        "exercises": stats.exercises,
        "duplicates_removed": stats.duplicates_removed,
        "threshold": threshold if threshold is not None else rt.settings.dedupe.near_dup_threshold,
    }
    update_run_summary(rt.paths.reports, "build-dataset", info, stats.per_adapter)
    return info


@app.command("crawl")
def crawl_cmd(
    university: str = typer.Option("all", "--university", "-u", help="Adapter slug, comma list, or 'all'."),
    year: Optional[int] = typer.Option(None, "--year", help="Only this year (must be published on the site)."),
    subject: Optional[SubjectChoice] = typer.Option(None, "--subject", help="Only this canonical subject."),
    incremental: bool = typer.Option(True, "--incremental/--no-incremental", help="Skip unchanged files (default on)."),
    ignore_robots: bool = typer.Option(False, "--ignore-robots", help="Do NOT honour robots.txt (prints a warning)."),
) -> None:
    """Discover and download subject/result PDFs."""
    rt = _runtime("crawl")
    try:
        result = run_crawl(rt, university, year, subject.value if subject else None, incremental, ignore_robots)
    except KeyError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc
    for slug, counts in result.items():
        typer.echo(f"{slug}: {counts}")
    report = read_json(rt.paths.reports / SOURCES_FILE, {}) or {}
    print_sources({k: v for k, v in report.get("adapters", {}).items() if k in result})


@app.command("extract")
def extract_cmd(
    path: Optional[Path] = typer.Option(None, "--path", help="DATA_DIR (or a raw/ subtree) to process; default data/raw."),
    force: bool = typer.Option(False, "--force", help="Re-extract even if the PDF hash is unchanged."),
) -> None:
    """Extract text from every raw PDF into data/extracted/."""
    rt = _runtime("extract")
    info = run_extract(rt, path, force)
    typer.echo(f"extracted={info['processed']} skipped={info['skipped_unchanged']} failed={info['failed']}")


@app.command("build-dataset")
def build_cmd(
    dedupe_threshold: Optional[float] = typer.Option(None, "--dedupe-threshold", min=0.01, max=1.0, help="Near-dup Jaccard threshold (default from settings: 0.85)."),
) -> None:
    """Normalize, split, deduplicate and write data/dataset/."""
    rt = _runtime("build-dataset")
    info = run_build(rt, dedupe_threshold)
    typer.echo(f"documents={info['documents']} exercises={info['exercises']} duplicates_removed={info['duplicates_removed']}")


@app.command("pipeline")
def pipeline_cmd(
    university: str = typer.Option("all", "--university", "-u", help="Adapter slug, comma list, or 'all'."),
    incremental: bool = typer.Option(True, "--incremental/--no-incremental"),
    ignore_robots: bool = typer.Option(False, "--ignore-robots"),
    dedupe_threshold: Optional[float] = typer.Option(None, "--dedupe-threshold", min=0.01, max=1.0),
) -> None:
    """crawl -> extract -> build-dataset."""
    rt = _runtime("pipeline")
    try:
        crawl = run_crawl(rt, university, None, None, incremental, ignore_robots)
    except KeyError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc
    extract = run_extract(rt, None)
    build = run_build(rt, dedupe_threshold)
    typer.echo(f"crawl: {sum(int(c.get('pdfs_downloaded', 0)) for c in crawl.values())} PDFs downloaded")
    typer.echo(f"extract: {extract['processed']} processed, {extract['skipped_unchanged']} unchanged")
    typer.echo(f"build: {build['documents']} documents, {build['exercises']} exercises")
    report = read_json(rt.paths.reports / SOURCES_FILE, {}) or {}
    print_sources({k: v for k, v in report.get("adapters", {}).items() if k in crawl})


@app.command("validate")
def validate_cmd() -> None:
    """Re-validate every dataset JSON against the DatasetDocument schema."""
    from examcrawler.dataset.builder import validate_dataset_dir

    rt = _runtime("validate")
    outcome = validate_dataset_dir(rt.paths.dataset)
    for rel, error in outcome.invalid.items():
        typer.echo(f"INVALID {rel}: {error}", err=True)
    typer.echo(f"valid={len(outcome.valid)} invalid={len(outcome.invalid)}")
    update_run_summary(
        rt.paths.reports,
        "validate",
        {"finished_at": now_iso(), "valid": len(outcome.valid), "invalid": sorted(outcome.invalid)},
    )
    if outcome.invalid:
        raise typer.Exit(code=1)


@app.command("list-adapters")
def list_adapters_cmd() -> None:
    """Print each adapter's slug, university, faculty and known unknowns."""
    from examcrawler.crawler.registry import adapter_classes

    root = find_project_root()
    for slug in adapter_classes():
        try:
            cfg = load_adapter_config(root, slug)
        except (OSError, ValueError, yaml.YAMLError) as exc:
            typer.echo(f"{slug}: <config error: {exc}>")
            continue
        typer.echo(f"{cfg.slug}")
        typer.echo(f"  university: {cfg.university}")
        typer.echo(f"  faculty:    {cfg.faculty or '-'}")
        typer.echo(f"  landing:    {', '.join(dict.fromkeys(u for urls in cfg.landing_pages.values() for u in urls))}")
        typer.echo("  known_unknowns:")
        for item in cfg.known_unknowns or ["(none recorded)"]:
            typer.echo(f"    - {item}")


@app.command("sources")
def sources_cmd() -> None:
    """Print which sources the last crawl of each university used (reports/sources_used.json)."""
    root = find_project_root()
    settings = load_settings(root)
    paths = ProjectPaths.from_settings(root, settings)
    report = read_json(paths.reports / SOURCES_FILE, {}) or {}
    if not report.get("adapters"):
        typer.echo("no sources report yet; run `crawl` first")
        raise typer.Exit(code=1)
    print_sources(report["adapters"])


@app.command("import-files")
def import_files_cmd(
    files: list[Path] = typer.Argument(..., exists=True, dir_okay=False, help="PDF or .zip files downloaded by hand."),
    university: str = typer.Option(..., "--university", "-u", help="Adapter slug the files belong to."),
    year: Optional[int] = typer.Option(None, "--year", help="Override the year guessed from the file name."),
    subject: Optional[ImportSubject] = typer.Option(
        None, "--subject", help="Override the guessed subject (_general: an answer sheet covering several subjects)."
    ),
    kind: ImportKind = typer.Option(ImportKind.subject, "--kind", help="'solution' for answer sheets (barem) and solutions."),
) -> None:
    """Add hand-downloaded PDFs/zips to data/raw/ (then run extract + build-dataset)."""
    if subject is ImportSubject.general and kind is not ImportKind.solution:
        raise typer.BadParameter("_general is only valid with --kind solution", param_hint="--subject")
    from examcrawler.crawler.base import AdapterContext, ConfigDrivenAdapter
    from examcrawler.crawler.importer import import_files
    from examcrawler.crawler.manifest import DownloadManifest
    from examcrawler.crawler.registry import create_adapter
    from examcrawler.http import HttpClient

    rt = _runtime("import")
    with HttpClient(rt.settings.http) as http:
        ctx = AdapterContext(
            root=rt.root,
            settings=rt.settings,
            paths=rt.paths,
            http=http,
            subjects=rt.subjects,
            manifest=DownloadManifest(rt.paths.reports / MANIFEST_FILE),
        )
        try:
            adapter = create_adapter(university, ctx)
        except KeyError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=2) from exc
        if not isinstance(adapter, ConfigDrivenAdapter):
            typer.echo(f"{university} does not support imports", err=True)
            raise typer.Exit(code=2)
        outcome = import_files(adapter, list(files), year, subject.value if subject else None, kind.value)
    for path in outcome.imported:
        typer.echo(f"imported  {path}")
    for path in outcome.unchanged:
        typer.echo(f"unchanged {path}")
    for url, reason in outcome.skipped.items():
        typer.echo(f"skipped   {url}: {reason}")
    typer.echo(f"imported={len(outcome.imported)} unchanged={len(outcome.unchanged)} skipped={len(outcome.skipped)}")
