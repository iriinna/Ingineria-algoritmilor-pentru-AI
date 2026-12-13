from __future__ import annotations

import json
import shutil
from pathlib import Path

from examcrawler.config import ProjectPaths, load_settings
from examcrawler.dataset.builder import build_dataset, validate_dataset_dir
from examcrawler.extract.pdf import extract_all
from examcrawler.models import DatasetDocument, ExtractedDocument

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _setup(project_root: Path) -> ProjectPaths:
    settings = load_settings(project_root)
    paths = ProjectPaths.from_settings(project_root, settings)
    paths.ensure()
    subject_dir = paths.raw / "upb" / "acs" / "2023" / "math" / "subject"
    subject_dir.mkdir(parents=True)
    shutil.copy(FIXTURES / "sample_subject.pdf", subject_dir / "sample_subject.pdf")
    shutil.copy(FIXTURES / "sample_subject.pdf", subject_dir / "sample_subject_reprint.pdf")
    other_year = paths.raw / "upb" / "acs" / "2022" / "math" / "subject"
    other_year.mkdir(parents=True)
    shutil.copy(FIXTURES / "sample_subject.pdf", other_year / "sample_subject.pdf")
    return paths


def _snapshot(directory: Path) -> dict[str, bytes]:
    return {p.relative_to(directory).as_posix(): p.read_bytes() for p in sorted(directory.rglob("*.json"))}


def test_end_to_end_fixture_pipeline(project_root: Path) -> None:
    settings = load_settings(project_root)
    paths = _setup(project_root)

    stats = extract_all(paths, settings.extraction)
    assert stats.processed == 3 and stats.failed == 0
    extracted = paths.extracted / "upb" / "acs" / "2023" / "math" / "subject" / "sample_subject.pdf.json"
    doc = ExtractedDocument.model_validate_json(extracted.read_text(encoding="utf-8"))
    assert doc.extractor == "pymupdf" and len(doc.pages) == 2
    assert doc.source_path == "data/raw/upb/acs/2023/math/subject/sample_subject.pdf"
    assert not any(page.is_ocr for page in doc.pages)

    again = extract_all(paths, settings.extraction)
    assert again.processed == 0 and again.skipped == 3

    build = build_dataset(paths, settings)
    assert build.documents == 2

    out = paths.dataset / "upb" / "acs" / "math" / "2023.json"
    data = json.loads(out.read_text(encoding="utf-8"))
    document = DatasetDocument.model_validate(data)
    assert document.university == "Politehnica Bucharest"
    assert document.faculty == "Automatic Control and Computers"
    assert document.year == 2023 and document.subject == "math"
    assert document.results.available is False
    assert document.results.source_files == [] and document.results.raw_text_ref is None
    assert len(document.source_files) == 2 and document.source_files[0].pages == 2

    texts = [ex.text for ex in document.exercises]
    assert not any("Universitatea" in t or "Pagina" in t for t in texts)
    assert sum("progresiei aritmetice" in t for t in texts) == 1
    assert document.exercises[0].id == "upb-acs-math-2023-001"
    assert [ex.id for ex in document.exercises] == [f"upb-acs-math-2023-{n:03d}" for n in range(1, len(texts) + 1)]
    assert any(ex.subparts for ex in document.exercises)
    assert document.metadata.duplicates_removed == document.metadata.exercise_count + 2
    assert all(ex.source_file.endswith("sample_subject.pdf") for ex in document.exercises)

    report = json.loads((paths.reports / "dedup_report.json").read_text(encoding="utf-8"))
    bucket = next(b for b in report["buckets"] if b["key"] == "upb_acs/math/2023")
    kept_ids = {ex.id for ex in document.exercises}
    assert all(r["kept_id"] in kept_ids for r in bucket["removed"])
    assert report["totals"]["removed"] == sum(len(b["removed"]) for b in report["buckets"])
    assert report["cross_bucket_groups"], "2022 and 2023 copies should share near_dup_groups"

    year_2022 = DatasetDocument.model_validate_json(
        (paths.dataset / "upb" / "acs" / "math" / "2022.json").read_text(encoding="utf-8")
    )
    assert [e.near_dup_group for e in year_2022.exercises] == [e.near_dup_group for e in document.exercises]

    index = json.loads((paths.dataset / "index.json").read_text(encoding="utf-8"))
    assert index["summary"]["documents"] == 2
    assert {d["path"] for d in index["documents"]} == {"upb/acs/math/2022.json", "upb/acs/math/2023.json"}

    outcome = validate_dataset_dir(paths.dataset)
    assert len(outcome.valid) == 2 and not outcome.invalid

    before = _snapshot(paths.dataset)
    report_before = (paths.reports / "dedup_report.json").read_bytes()
    build_dataset(paths, settings)
    after = _snapshot(paths.dataset)
    assert (paths.reports / "dedup_report.json").read_bytes() == report_before
    assert before.keys() == after.keys()
    for key in before:
        a = json.loads(before[key])
        b = json.loads(after[key])
        if "metadata" in a:
            a["metadata"].pop("crawled_at")
            b["metadata"].pop("crawled_at")
        assert a == b, key


def test_results_attached_when_present(project_root: Path) -> None:
    settings = load_settings(project_root)
    paths = _setup(project_root)
    results_dir = paths.raw / "upb" / "acs" / "2023" / "_general" / "results"
    results_dir.mkdir(parents=True)
    shutil.copy(FIXTURES / "sample_subject.pdf", results_dir / "rezultate_2023.pdf")

    extract_all(paths, settings.extraction)
    build_dataset(paths, settings)
    document = DatasetDocument.model_validate_json(
        (paths.dataset / "upb" / "acs" / "math" / "2023.json").read_text(encoding="utf-8")
    )
    assert document.results.available is True
    assert document.results.source_files[0].path == "data/raw/upb/acs/2023/_general/results/rezultate_2023.pdf"
    assert document.results.raw_text_ref == "data/extracted/upb/acs/2023/_general/results/rezultate_2023.pdf.json"
    assert all("results" not in ex.source_file for ex in document.exercises)

    no_results = DatasetDocument.model_validate_json(
        (paths.dataset / "upb" / "acs" / "math" / "2022.json").read_text(encoding="utf-8")
    )
    assert no_results.results.available is False
