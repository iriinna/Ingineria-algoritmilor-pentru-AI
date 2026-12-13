from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import respx

from examcrawler.config import ProjectPaths, load_settings, load_subject_map
from examcrawler.crawler.base import AdapterContext
from examcrawler.crawler.manifest import DownloadManifest
from examcrawler.crawler.registry import adapter_classes, create_adapter, resolve_slugs
from examcrawler.http import HttpClient
from examcrawler.models import ManifestEntry

FIXTURES = Path(__file__).resolve().parent / "fixtures"
HOST = "https://mock-univ.test"

PDF_PATHS = [
    "/files/2023/matematica_2023.pdf",
    "/files/2023/informatica_2023.pdf",
    "/files/2023/anunt.pdf",
    "/files/2022/subiect-varianta1.pdf",
    "/files/2022/subiect-fizica.PDF",
    "/files/2023/rezultate_finale_2023.pdf",
    "/files/2022/rezultate_informatica_2022.pdf",
]


def _html(name: str) -> str:
    return (FIXTURES / "sample_html" / name).read_text(encoding="utf-8")


def _install_routes(router: respx.MockRouter, pdf_bytes: bytes) -> None:
    router.get(f"{HOST}/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: *\nDisallow: /private/\n")
    )
    router.get(f"{HOST}/admitere/subiecte/").mock(return_value=httpx.Response(200, html=_html("subjects.html")))
    router.get(f"{HOST}/admitere/rezultate/").mock(return_value=httpx.Response(200, html=_html("results.html")))
    router.get(f"{HOST}/admitere/2022/").mock(return_value=httpx.Response(200, html=_html("year_2022.html")))
    for path in PDF_PATHS:
        body = pdf_bytes + f"\n% {path}\n".encode()
        headers = {"content-type": "application/pdf", "etag": f'"{path}-v1"'}
        router.get(f"{HOST}{path}").mock(return_value=httpx.Response(200, content=body, headers=headers))
        router.head(f"{HOST}{path}").mock(return_value=httpx.Response(200, headers=headers))


def _context(root: Path, incremental: bool = True) -> tuple[AdapterContext, HttpClient]:
    settings = load_settings(root)
    paths = ProjectPaths.from_settings(root, settings)
    paths.ensure()
    http = HttpClient(settings.http, sleep=lambda _s: None)
    ctx = AdapterContext(
        root=root,
        settings=settings,
        paths=paths,
        http=http,
        subjects=load_subject_map(root),
        manifest=DownloadManifest(paths.reports / "download_manifest.jsonl"),
        incremental=incremental,
    )
    return ctx, http


def test_registry_lists_all_adapters(project_root: Path) -> None:
    slugs = list(adapter_classes())
    assert slugs == ["ase", "uaic", "ubb", "unibuc", "upb", "upb_acs", "upb_etti", "utcn"]
    assert resolve_slugs("all") == slugs
    with pytest.raises(KeyError):
        resolve_slugs("nope")
    for slug in slugs:
        assert (project_root / "config" / "adapters" / f"{slug}.yaml").is_file()


def test_discovery_and_download(mock_adapter_config: Path, project_root: Path, sample_pdf_bytes: bytes) -> None:
    with respx.mock(assert_all_called=False) as router:
        _install_routes(router, sample_pdf_bytes)
        ctx, http = _context(project_root)
        with http:
            adapter = create_adapter("ubb", ctx)
            assert adapter.discover_years() == [2021, 2022, 2023]
            assert adapter.discover_subjects(2023) == ["math", "programming"]
            assert adapter.discover_subjects(2022) == ["math", "physics"]
            assert adapter.discover_pdf_urls(2023, "math", "subject") == [f"{HOST}/files/2023/matematica_2023.pdf"]
            assert adapter.discover_pdf_urls(2022, "math", "subject") == [f"{HOST}/files/2022/subiect-varianta1.pdf"]
            assert adapter.discover_pdf_urls(2023, "_general", "results") == [f"{HOST}/files/2023/rezultate_finale_2023.pdf"]
            assert adapter.discover_pdf_urls(2022, "programming", "results") == [
                f"{HOST}/files/2022/rezultate_informatica_2022.pdf"
            ]
            all_urls = [link.url for link in adapter.catalog()]
            assert not any("regulament" in u or u.endswith(".docx") or "anunt" in u for u in all_urls)
            assert all(link.method == "static" for link in adapter.catalog())

            stats = adapter.crawl()

    raw = project_root / "data" / "raw" / "ubb" / "mate_info"
    assert (raw / "2023" / "math" / "subject" / "matematica_2023.pdf").is_file()
    assert (raw / "2023" / "programming" / "subject" / "informatica_2023.pdf").is_file()
    assert (raw / "2022" / "physics" / "subject" / "subiect-fizica.pdf").is_file()
    assert (raw / "2023" / "_general" / "results" / "rezultate_finale_2023.pdf").is_file()
    assert (raw / "2022" / "programming" / "results" / "rezultate_informatica_2022.pdf").is_file()
    assert stats.pdfs_downloaded == 6
    assert stats.pdfs_discovered == 7

    manifest_lines = (project_root / "reports" / "download_manifest.jsonl").read_text(encoding="utf-8").splitlines()
    entries = [ManifestEntry.model_validate_json(line) for line in manifest_lines]
    assert len(entries) == 6
    first = next(e for e in entries if e.url.endswith("matematica_2023.pdf"))
    assert first.path == "data/raw/ubb/mate_info/2023/math/subject/matematica_2023.pdf"
    assert first.kind == "subject" and first.year == 2023 and first.subject == "math" and first.adapter == "ubb"
    assert first.http_status == 200 and first.etag == '"/files/2023/matematica_2023.pdf-v1"'

    failures = json.loads((project_root / "reports" / "crawl_failures.json").read_text(encoding="utf-8"))
    reasons = {(f["stage"], f["url"]): f["reason"] for f in failures}
    assert any("robots" in r for (stage, url), r in reasons.items() if url.endswith("fizica_2021.pdf"))
    assert any("Google Drive" in r for (_stage, url), r in reasons.items() if "drive.google.com" in url)


def test_incremental_rerun_skips_unchanged(mock_adapter_config: Path, project_root: Path, sample_pdf_bytes: bytes) -> None:
    with respx.mock(assert_all_called=False) as router:
        _install_routes(router, sample_pdf_bytes)
        ctx, http = _context(project_root)
        with http:
            create_adapter("ubb", ctx).crawl()
        manifest_path = project_root / "reports" / "download_manifest.jsonl"
        before = manifest_path.read_bytes()

        ctx2, http2 = _context(project_root)
        with http2:
            stats = create_adapter("ubb", ctx2).crawl()
        assert stats.pdfs_downloaded == 0
        assert stats.pdfs_skipped == 6
        assert manifest_path.read_bytes() == before
        head_calls = [c for c in router.calls if c.request.method == "HEAD"]
        assert len(head_calls) == 6


def test_year_and_subject_filters(mock_adapter_config: Path, project_root: Path, sample_pdf_bytes: bytes) -> None:
    with respx.mock(assert_all_called=False) as router:
        _install_routes(router, sample_pdf_bytes)
        ctx, http = _context(project_root)
        with http:
            stats = create_adapter("ubb", ctx).crawl(year=2023, subject="math")
    assert stats.pdfs_downloaded == 2
    raw = project_root / "data" / "raw" / "ubb" / "mate_info"
    assert not (raw / "2022").exists()


def test_unreachable_site_is_logged_not_fatal(mock_adapter_config: Path, project_root: Path) -> None:
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{HOST}/robots.txt").mock(return_value=httpx.Response(404))
        router.get(url__startswith=f"{HOST}/admitere/").mock(side_effect=httpx.ConnectError("boom"))
        ctx, http = _context(project_root)
        with http:
            stats = create_adapter("ubb", ctx).crawl()
    assert stats.years == [] and stats.pdfs_downloaded == 0 and stats.errors >= 1
    failures = json.loads((project_root / "reports" / "crawl_failures.json").read_text(encoding="utf-8"))
    assert {f["stage"] for f in failures} == {"discover"}
    assert all(f["adapter"] == "ubb" for f in failures)
