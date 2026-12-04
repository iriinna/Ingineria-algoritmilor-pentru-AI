"""Dataset builder: extracted JSON -> normalized exercises -> dedupe -> one JSON per
(university, faculty, subject, year), plus data/dataset/index.json, data/dataset/members.jsonl
(every extracted exercise with its duplicate group) and the dedup report."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from pydantic import ValidationError

from examcrawler import PARSER_VERSION
from examcrawler.config import AdapterConfig, ProjectPaths, Settings, load_all_adapter_configs
from examcrawler.crawler.manifest import DownloadManifest
from examcrawler.dataset.exam_type import guess_exam_type
from examcrawler.dataset.solutions import ANSWER_CHECK_FILE, Link, SolutionLinker
from examcrawler.dedupe.deduper import DedupItem, Deduper, DedupResult
from examcrawler.logging_setup import get_logger
from examcrawler.models import (
    GENERAL_SUBJECT,
    SUBJECTS,
    DatasetDocument,
    DatasetMetadata,
    DedupReport,
    DedupTotals,
    ExamType,
    Exercise,
    ExtractedDocument,
    ExtractorName,
    GroupMember,
    ResultSourceFile,
    Results,
    SourceFile,
)
from examcrawler.normalize.splitter import ExerciseSplitter
from examcrawler.normalize.text import normalize_pages
from examcrawler.reports import DEDUP_REPORT_FILE, MANIFEST_FILE, now_iso, read_json, write_json, write_jsonl

log = get_logger(__name__)

MEMBERS_FILE = "members.jsonl"

_EXTRACTOR_ORDER: tuple[ExtractorName, ...] = ("pymupdf", "pdfplumber", "ocr")


@dataclass
class ExtractedFile:
    adapter: AdapterConfig
    year: int
    subject: str
    kind: str
    json_path: Path
    document: ExtractedDocument


@dataclass
class Bucket:
    adapter: AdapterConfig
    subject: str
    year: int
    subject_files: list[ExtractedFile] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.adapter.slug}/{self.subject}/{self.year}"


@dataclass
class BuildStats:
    documents: int = 0
    exercises: int = 0
    duplicates_removed: int = 0
    per_adapter: dict[str, dict[str, int]] = field(default_factory=dict)


class DatasetBuilder:
    def __init__(self, paths: ProjectPaths, settings: Settings, adapters: dict[str, AdapterConfig] | None = None) -> None:
        self.paths = paths
        self.settings = settings
        self.adapters = adapters if adapters is not None else load_all_adapter_configs(paths.root)
        self._by_dirs = {(cfg.university_slug, cfg.faculty_dir): cfg for cfg in self.adapters.values()}
        self.manifest = DownloadManifest(paths.reports / MANIFEST_FILE)
        self.links: dict[str, Link] = {}
        self.exam_types: dict[str, ExamType] = {}  # by source file
        self.extraction: dict[str, ExtractorName] = {}  # by item uid

    def _load_extracted(self) -> list[ExtractedFile]:
        files: list[ExtractedFile] = []
        if not self.paths.extracted.is_dir():
            return files
        for json_path in sorted(self.paths.extracted.rglob("*.pdf.json"), key=lambda p: p.as_posix()):
            rel = json_path.relative_to(self.paths.extracted).parts
            if len(rel) != 6:
                log.warning("unexpected_extracted_layout", path=self.paths.rel(json_path))
                continue
            uni, fac, year_s, subject, kind, _name = rel
            adapter = self._by_dirs.get((uni, fac))
            if adapter is None:
                log.warning("no_adapter_for_path", path=self.paths.rel(json_path))
                continue
            if not year_s.isdigit() or kind not in ("subject", "results", "solution"):
                log.warning("unexpected_extracted_layout", path=self.paths.rel(json_path))
                continue
            if kind == "subject" and subject not in SUBJECTS:
                log.warning("unknown_subject_dir", path=self.paths.rel(json_path))
                continue
            raw = read_json(json_path, None)
            if raw is None:
                log.warning("unreadable_extracted", path=self.paths.rel(json_path))
                continue
            try:
                document = ExtractedDocument.model_validate(raw)
            except ValidationError as exc:
                log.warning("invalid_extracted", path=self.paths.rel(json_path), error=str(exc))
                continue
            files.append(ExtractedFile(adapter, int(year_s), subject, kind, json_path, document))
        return files

    def _crawled_at(self, files: list[ExtractedFile]) -> str:
        stamps = [s for f in files if (s := self.manifest.fetched_at_for_path(f.document.source_path))]
        return max(stamps) if stamps else now_iso()

    def _exam_type(self, f: ExtractedFile) -> ExamType:
        path = f.document.source_path
        names = [PurePosixPath(path).name, *self.manifest.urls_for_path(path)]
        return guess_exam_type(names, self.manifest.source_pages_for_path(path), f.adapter.exam_type)

    @staticmethod
    def _dominant_extractor(files: list[ExtractedFile]) -> ExtractorName:
        counts = Counter(page.extractor for f in files for page in f.document.pages)
        if not counts:
            return "pymupdf"
        return max(_EXTRACTOR_ORDER, key=lambda name: (counts.get(name, 0), -_EXTRACTOR_ORDER.index(name)))

    def build(self, threshold: float | None = None) -> BuildStats:
        dedupe_settings = self.settings.dedupe.model_copy(
            update={"near_dup_threshold": threshold} if threshold is not None else {}
        )
        files = self._load_extracted()
        if not files:
            # Nothing extracted (fresh checkout, extract not run, wrong data dir): leave the
            # existing dataset alone instead of treating every file in it as stale.
            log.warning("no_extracted_files", path=self.paths.rel(self.paths.extracted))
            return BuildStats()
        buckets: dict[str, Bucket] = {}
        results_by_year: dict[tuple[str, int], list[ExtractedFile]] = {}
        solution_files: list[ExtractedFile] = []
        for f in files:
            if f.kind == "subject":
                bucket = buckets.setdefault(
                    f"{f.adapter.slug}/{f.subject}/{f.year}", Bucket(f.adapter, f.subject, f.year)
                )
                bucket.subject_files.append(f)
            elif f.kind == "solution":
                solution_files.append(f)
            else:
                results_by_year.setdefault((f.adapter.slug, f.year), []).append(f)

        items: dict[str, list[DedupItem]] = {}
        for key in sorted(buckets):
            bucket = buckets[key]
            splitter = ExerciseSplitter(subject=bucket.subject)
            items[key] = []
            for f in sorted(bucket.subject_files, key=lambda x: x.document.source_path):
                pages = normalize_pages([p.text for p in f.document.pages], self.settings.normalization)
                drafts = splitter.split(pages)
                self.exam_types[f.document.source_path] = self._exam_type(f)
                for draft in drafts:
                    uid = f"{f.document.source_path}#{draft.index}"
                    self.extraction[uid] = f.document.pages[draft.source_page - 1].extractor
                    items[key].append(
                        DedupItem(
                            uid=uid,
                            bucket=key,
                            source_file=f.document.source_path,
                            source_page=draft.source_page,
                            index=draft.index,
                            text=draft.text,
                            subparts=list(draft.subparts),
                            order_key=(bucket.adapter.slug, bucket.year, bucket.subject),
                            label=draft.label,
                            group=draft.group,
                        )
                    )
                log.info("split", file=f.document.source_path, exercises=len(drafts))

        linker = SolutionLinker(self.paths.root, self.settings.normalization)
        for f in solution_files:
            linker.add_document(f.adapter.slug, f.year, f.subject, f.document)
        self.links = linker.link([item for key in sorted(items) for item in items[key]])
        check_path = self.paths.reports / ANSWER_CHECK_FILE
        write_json(check_path, linker.report())
        check_path.with_suffix(".md").write_text(linker.report_markdown(), encoding="utf-8")

        result = Deduper(dedupe_settings).run(items)
        return self._write(buckets, results_by_year, result, dedupe_settings.near_dup_threshold)

    def _results_for(self, bucket: Bucket, results_by_year: dict[tuple[str, int], list[ExtractedFile]]) -> Results:
        candidates = [
            f
            for f in results_by_year.get((bucket.adapter.slug, bucket.year), [])
            if f.subject in (bucket.subject, GENERAL_SUBJECT)
        ]
        candidates.sort(key=lambda f: f.document.source_path)
        if not candidates:
            return Results(available=False, source_files=[], raw_text_ref=None)
        return Results(
            available=True,
            source_files=[ResultSourceFile(path=f.document.source_path, sha256=f.document.sha256) for f in candidates],
            raw_text_ref=self.paths.rel(candidates[0].json_path),
        )

    def _write(
        self,
        buckets: dict[str, Bucket],
        results_by_year: dict[tuple[str, int], list[ExtractedFile]],
        result: DedupResult,
        threshold: float,
    ) -> BuildStats:
        stats = BuildStats()
        dataset_dir = self.paths.dataset
        dataset_dir.mkdir(parents=True, exist_ok=True)
        written: set[Path] = set()
        index_entries: list[dict[str, object]] = []
        uid_to_id: dict[str, str] = {}

        for key in sorted(buckets):
            bucket = buckets[key]
            # Numbered together with the removed duplicates: another duplicate threshold must not
            # move an id to another exercise.
            found = result.kept.get(key, []) + [dup for dup, *_ in result.removed.get(key, [])]
            found.sort(key=lambda it: (it.source_file, it.source_page, it.index))
            kept_uids = {it.uid for it in result.kept.get(key, [])}
            exercises: list[Exercise] = []
            for n, item in enumerate(found, start=1):
                if item.uid not in kept_uids:
                    continue
                ex_id = f"{bucket.adapter.id_prefix}-{bucket.subject}-{bucket.year}-{n:03d}"
                uid_to_id[item.uid] = ex_id
                link = self.links.get(item.uid, Link())
                exercises.append(
                    Exercise(
                        id=ex_id,
                        index=item.index,
                        text=item.text,
                        subparts=item.subparts,
                        source_file=item.source_file,
                        page=item.source_page,
                        subject=bucket.subject,  # type: ignore[arg-type]
                        faculty=bucket.adapter.faculty,
                        year=bucket.year,
                        exam_type=self.exam_types[item.source_file],
                        extraction=self.extraction[item.uid],
                        content_hash=result.hashes[item.uid],
                        near_dup_group=result.groups[item.uid],
                        group_size=result.group_size(item.uid),
                        number=item.label,
                        group=item.group,
                        answer=link.answer,
                        answer_source=link.answer_source,
                        solution=link.solution,
                    )
                )
            removed_count = len(result.removed.get(key, []))
            files_sorted = sorted(bucket.subject_files, key=lambda f: f.document.source_path)
            source_urls: set[str] = set()
            for f in files_sorted:
                source_urls.update(self.manifest.urls_for_path(f.document.source_path))
            results = self._results_for(bucket, results_by_year)
            for rf in results.source_files:
                source_urls.update(self.manifest.urls_for_path(rf.path))

            document = DatasetDocument(
                university=bucket.adapter.university,
                faculty=bucket.adapter.faculty,
                subject=bucket.subject,  # type: ignore[arg-type]
                year=bucket.year,
                source_urls=sorted(source_urls),
                source_files=[
                    SourceFile(path=f.document.source_path, sha256=f.document.sha256, pages=len(f.document.pages))
                    for f in files_sorted
                ],
                results=results,
                exercises=exercises,
                metadata=DatasetMetadata(
                    crawled_at=self._crawled_at(files_sorted),
                    extractor=self._dominant_extractor(files_sorted),
                    parser_version=PARSER_VERSION,
                    exercise_count=len(exercises),
                    duplicates_removed=removed_count,
                ),
            )
            payload = document.model_dump(mode="json")
            DatasetDocument.model_validate(payload)

            out = (
                dataset_dir
                / bucket.adapter.university_slug
                / bucket.adapter.faculty_dir
                / bucket.subject
                / f"{bucket.year}.json"
            )
            write_json(out, payload)
            written.add(out.resolve())
            stats.documents += 1
            stats.exercises += len(exercises)
            stats.duplicates_removed += removed_count
            per = stats.per_adapter.setdefault(bucket.adapter.slug, {"exercises_extracted": 0, "duplicates_removed": 0})
            per["exercises_extracted"] += len(exercises)
            per["duplicates_removed"] += removed_count
            index_entries.append(
                {
                    "path": PurePosixPath(out.relative_to(dataset_dir).as_posix()).as_posix(),
                    "adapter": bucket.adapter.slug,
                    "university": bucket.adapter.university,
                    "faculty": bucket.adapter.faculty,
                    "subject": bucket.subject,
                    "year": bucket.year,
                    "exercise_count": len(exercises),
                    "duplicates_removed": removed_count,
                    "answers": sum(ex.answer is not None for ex in exercises),
                    "solutions": sum(ex.solution is not None for ex in exercises),
                    "results_available": results.available,
                }
            )

        self._remove_stale(written)
        self._write_index(index_entries, stats)
        self._write_members(buckets, result, uid_to_id)
        self._write_report(result, uid_to_id, threshold)
        return stats

    def _write_members(self, buckets: dict[str, Bucket], result: DedupResult, uid_to_id: dict[str, str]) -> None:
        rows: list[dict[str, object]] = []
        for key in sorted(buckets):
            bucket = buckets[key]
            copies: list[tuple[DedupItem, DedupItem, str | None, float | None]] = [
                *((item, item, None, None) for item in result.kept.get(key, [])),
                *result.removed.get(key, []),
            ]
            for item, representative, match_type, similarity in sorted(
                copies, key=lambda c: (c[0].source_file, c[0].source_page, c[0].index)
            ):
                member = GroupMember(
                    uid=item.uid,
                    near_dup_group=result.groups[item.uid],
                    group_size=result.group_size(item.uid),
                    representative_id=uid_to_id[representative.uid],
                    is_representative=item is representative,
                    match_type=match_type,  # type: ignore[arg-type]
                    similarity=similarity,
                    university=bucket.adapter.university,
                    faculty=bucket.adapter.faculty,
                    subject=bucket.subject,  # type: ignore[arg-type]
                    year=bucket.year,
                    exam_type=self.exam_types[item.source_file],
                    source_file=item.source_file,
                    page=item.source_page,
                    index=item.index,
                    extraction=self.extraction[item.uid],
                    text=item.text,
                    subparts=item.subparts,
                    answer=self.links.get(item.uid, Link()).answer,
                )
                rows.append(member.model_dump(mode="json"))
        write_jsonl(self.paths.dataset / MEMBERS_FILE, rows)

    def _remove_stale(self, written: set[Path]) -> None:
        """Delete only builder-owned files (<uni>/<fac>/<subject>/<year>.json of a known adapter)
        that this run did not write; anything else in the dataset tree is left alone."""
        for path in sorted(self.paths.dataset.rglob("*.json")):
            rel = path.relative_to(self.paths.dataset).parts
            owned = (
                len(rel) == 4
                and (rel[0], rel[1]) in self._by_dirs
                and rel[2] in SUBJECTS
                and path.stem.isdigit()
            )
            if owned and path.resolve() not in written:
                path.unlink()
                log.info("removed_stale_dataset_file", path=self.paths.rel(path))

    def _write_index(self, entries: list[dict[str, object]], stats: BuildStats) -> None:
        by_subject: Counter[str] = Counter()
        by_adapter: Counter[str] = Counter()
        years: set[int] = set()
        for entry in entries:
            by_subject[str(entry["subject"])] += int(entry["exercise_count"])  # type: ignore[call-overload]
            by_adapter[str(entry["adapter"])] += int(entry["exercise_count"])  # type: ignore[call-overload]
            years.add(int(entry["year"]))  # type: ignore[call-overload]
        write_json(
            self.paths.dataset / "index.json",
            {
                "parser_version": PARSER_VERSION,
                "documents": entries,
                "summary": {
                    "documents": stats.documents,
                    "exercises": stats.exercises,
                    "duplicates_removed": stats.duplicates_removed,
                    "exercises_by_subject": dict(sorted(by_subject.items())),
                    "exercises_by_adapter": dict(sorted(by_adapter.items())),
                    "years": sorted(years),
                },
            },
        )

    def _write_report(self, result: DedupResult, uid_to_id: dict[str, str], threshold: float) -> None:
        buckets = []
        totals = DedupTotals()
        for report in result.bucket_reports:
            removed = [
                item.model_copy(update={"kept_id": uid_to_id.get(item.kept_id, item.kept_id)})
                for item in report.removed
            ]
            buckets.append(report.model_copy(update={"removed": removed}))
            totals.before += report.before
            totals.after += report.after
            totals.removed += len(report.removed)
        cross = [
            group.model_copy(update={"members": [uid_to_id.get(m, m) for m in group.members]})
            for group in result.cross_groups
        ]
        report_doc = DedupReport(threshold=threshold, buckets=buckets, cross_bucket_groups=cross, totals=totals)
        write_json(self.paths.reports / DEDUP_REPORT_FILE, report_doc.model_dump(mode="json"))


def build_dataset(paths: ProjectPaths, settings: Settings, threshold: float | None = None) -> BuildStats:
    return DatasetBuilder(paths, settings).build(threshold)


@dataclass
class ValidationOutcome:
    valid: list[str] = field(default_factory=list)
    invalid: dict[str, str] = field(default_factory=dict)


def validate_dataset_dir(dataset_dir: Path) -> ValidationOutcome:
    outcome = ValidationOutcome()
    if not dataset_dir.is_dir():
        return outcome
    for path in sorted(dataset_dir.rglob("*.json")):
        if path.name == "index.json" and path.parent == dataset_dir:
            continue
        rel = path.relative_to(dataset_dir).as_posix()
        try:
            DatasetDocument.model_validate_json(path.read_text(encoding="utf-8"))
            outcome.valid.append(rel)
        except (ValidationError, ValueError) as exc:
            outcome.invalid[rel] = str(exc)
    return outcome
