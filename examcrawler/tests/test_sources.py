"""Direct PDFs, zip archives, fallback sources, download-link patterns, the sources report and
manual imports. Offline: HTTP is mocked with respx."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import respx
import yaml

from examcrawler.config import ProjectPaths, load_settings, load_subject_map
from examcrawler.crawler.base import ARCHIVE_SEP, AdapterContext, BaseAdapter
from examcrawler.crawler.importer import import_files, zip_bytes
from examcrawler.crawler.manifest import DownloadManifest
from examcrawler.crawler.registry import create_adapter
from examcrawler.http import HttpClient

HOST = "https://mock-univ.test"
AGG = "https://mock-aggregator.test"


def _write_config(root: Path, slug: str, **overrides: object) -> None:
    path = root / "config" / "adapters" / f"{slug}.yaml"
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    config.update(
        {
            "base_urls": [f"{HOST}/"],
            "landing_pages": {"subjects": [f"{HOST}/subiecte/"]},
            "fallback_landing_pages": [],
            "direct_pdfs": [],
        }
    )
    config.update(overrides)
    path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _context(root: Path) -> tuple[AdapterContext, HttpClient]:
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
    )
    return ctx, http


def _robots(router: respx.MockRouter, host: str, body: str = "User-agent: *\nDisallow:\n") -> None:
    router.get(f"{host}/robots.txt").mock(return_value=httpx.Response(200, text=body))


def _pdf(router: respx.MockRouter, url: str, pdf: bytes) -> None:
    router.get(url).mock(return_value=httpx.Response(200, content=pdf + url.encode(), headers={"content-type": "application/pdf"}))


def _crawl(root: Path, slug: str) -> BaseAdapter:
    ctx, http = _context(root)
    with http:
        adapter = create_adapter(slug, ctx)
        adapter.crawl()
    return adapter


def test_direct_pdf_and_sources_report(project_root: Path, sample_pdf_bytes: bytes) -> None:
    _write_config(
        project_root,
        "utcn",
        direct_pdfs=[{"url": f"{HOST}/docs/Teste-Grila.pdf", "year": 2025, "subject": "math"}],
    )
    page = '<html><body><a href="/f/plan_invatamant_2025.pdf">Plan de învățământ 2025</a></body></html>'
    with respx.mock(assert_all_called=False) as router:
        _robots(router, HOST)
        router.get(f"{HOST}/subiecte/").mock(return_value=httpx.Response(200, html=page))
        _pdf(router, f"{HOST}/docs/Teste-Grila.pdf", sample_pdf_bytes)
        adapter = _crawl(project_root, "utcn")

    assert adapter.stats.pdfs_downloaded == 1
    assert (project_root / "data/raw/utcn/ac/2025/math/subject/Teste-Grila.pdf").is_file()
    report = adapter.sources_report()
    assert report["used"] == [f"{HOST}/docs/Teste-Grila.pdf"]
    landing = next(s for s in report["sources"] if s["url"] == f"{HOST}/subiecte/")
    assert landing["used"] is False and landing["pdf_links_kept"] == 0
    manifest = (project_root / "reports/download_manifest.jsonl").read_text(encoding="utf-8")
    assert json.loads(manifest.splitlines()[0])["source_page"] == f"{HOST}/docs/Teste-Grila.pdf"


def test_zip_archive_members_are_classified(project_root: Path, sample_pdf_bytes: bytes) -> None:
    _write_config(project_root, "uaic")
    archive = zip_bytes(
        {
            "2019-subiect-info.pdf": sample_pdf_bytes + b"a",
            "2019-barem-info.pdf": sample_pdf_bytes + b"b",
            "2024-subiect-info.pdf": sample_pdf_bytes + b"c",
            "readme.txt": b"x",
        }
    )
    page = f'<html><body><h2>Subiecte anterioare</h2><a href="{HOST}/arch/FII-INFO.ZIP">Subiecte Informatică</a></body></html>'
    with respx.mock(assert_all_called=False) as router:
        _robots(router, HOST)
        router.get(f"{HOST}/subiecte/").mock(return_value=httpx.Response(200, html=page))
        router.get(f"{HOST}/arch/FII-INFO.ZIP").mock(return_value=httpx.Response(200, content=archive))
        adapter = _crawl(project_root, "uaic")

    raw = project_root / "data/raw/uaic/info"
    assert (raw / "2019/programming/subject/2019-subiect-info.pdf").is_file()
    assert (raw / "2024/programming/subject/2024-subiect-info.pdf").is_file()
    assert not list(raw.rglob("*barem*"))
    archive_src = adapter.sources[f"{HOST}/arch/FII-INFO.ZIP"]
    assert archive_src.role == "archive" and archive_src.downloaded == 2
    assert f"{HOST}/arch/FII-INFO.ZIP{ARCHIVE_SEP}2019-subiect-info.pdf" in adapter.link_sources


def test_archive_blocked_by_robots_is_reported(project_root: Path) -> None:
    _write_config(project_root, "uaic")
    page = f'<html><body><a href="{AGG}/FII-MATE.zip">Subiecte Matematică</a></body></html>'
    with respx.mock(assert_all_called=False) as router:
        _robots(router, HOST)
        _robots(router, AGG, "User-agent: *\nDisallow: /\n")
        router.get(f"{HOST}/subiecte/").mock(return_value=httpx.Response(200, html=page))
        zip_route = router.get(f"{AGG}/FII-MATE.zip").mock(return_value=httpx.Response(200, content=b"PK"))
        adapter = _crawl(project_root, "uaic")
    assert not zip_route.called
    record = adapter.sources[f"{AGG}/FII-MATE.zip"]
    assert record.status == "robots" and not record.used


def test_fallback_only_fills_missing_years(project_root: Path, sample_pdf_bytes: bytes) -> None:
    _write_config(
        project_root,
        "upb",
        base_urls=[f"{HOST}/"],
        fallback_landing_pages=[f"{AGG}/upb/"],
        download_link_patterns=[r"^https://mock-aggregator\.test/.+/\d+-[^/]+/file$"],
    )
    primary = '<html><body><a href="/2024/Algebra_si_Analiza_AAM_(Varianta_A).pdf">Algebra si Analiza</a></body></html>'
    fallback = (
        "<html><body><ul>"
        '<li>Admitere Politehnica 2024 – algebră și analiză <a href="/upb/2201-admitere-2024-algebra/file">Descarcă</a></li>'
        '<li>Admitere Politehnica 2012 – algebră și analiză <a href="/upb/2021-admitere-politehnica-2012-algebra/file">Descarcă</a></li>'
        "</ul></body></html>"
    )
    with respx.mock(assert_all_called=False) as router:
        _robots(router, HOST)
        _robots(router, AGG)
        router.get(f"{HOST}/subiecte/").mock(return_value=httpx.Response(200, html=primary))
        router.get(f"{AGG}/upb/").mock(return_value=httpx.Response(200, html=fallback))
        _pdf(router, f"{HOST}/2024/Algebra_si_Analiza_AAM_(Varianta_A).pdf", sample_pdf_bytes)
        not_needed = router.get(f"{AGG}/upb/2201-admitere-2024-algebra/file")
        _pdf(router, f"{AGG}/upb/2021-admitere-politehnica-2012-algebra/file", sample_pdf_bytes)
        adapter = _crawl(project_root, "upb")

    assert not not_needed.called
    raw = project_root / "data/raw/upb/comun"
    assert (raw / "2012/math/subject/2021-admitere-politehnica-2012-algebra.pdf").is_file()
    assert sorted(adapter.sources_report()["used"]) == [f"{AGG}/upb/", f"{HOST}/subiecte/"]


def test_upb_ignores_university_of_bucharest_section(project_root: Path, sample_pdf_bytes: bytes) -> None:
    _write_config(project_root, "upb", base_urls=[f"{HOST}/"], landing_pages={"subjects": ["https://admiterepoli.com/subiecte"]})
    page = (
        "<html><body><h3>Admitere 2025</h3>"
        f'<a href="{HOST}/2025/Informatica_I_(Varianta_S).pdf">Info</a>'
        "<h3>MateInfoUB I</h3>"
        f'<a href="{HOST}/2025/ub_mate_2025.pdf">Mate</a>'
        "</body></html>"
    )
    with respx.mock(assert_all_called=False) as router:
        _robots(router, HOST)
        _robots(router, "https://admiterepoli.com")
        router.get("https://admiterepoli.com/subiecte").mock(return_value=httpx.Response(200, html=page))
        _pdf(router, f"{HOST}/2025/Informatica_I_(Varianta_S).pdf", sample_pdf_bytes)
        ub = router.get(f"{HOST}/2025/ub_mate_2025.pdf")
        adapter = _crawl(project_root, "upb")
    assert adapter.stats.pdfs_downloaded == 1 and not ub.called
    assert (project_root / "data/raw/upb/comun/2025/programming/subject/Informatica_I__Varianta_S.pdf").is_file()


def test_import_files_from_zip(project_root: Path, sample_pdf_bytes: bytes, tmp_path: Path) -> None:
    _write_config(project_root, "uaic")
    archive = tmp_path / "FII-MATE.zip"
    archive.write_bytes(
        zip_bytes(
            {
                "FII-MATE/Subiect_Adm_Matematica-2018.pdf": sample_pdf_bytes + b"1",
                "FII-MATE/Barem-Mate-2018.pdf": sample_pdf_bytes + b"2",
            }
        )
    )
    ctx, http = _context(project_root)
    with http:
        adapter = create_adapter("uaic", ctx)
        outcome = import_files(adapter, [archive])  # type: ignore[arg-type]
        again = import_files(adapter, [archive])  # type: ignore[arg-type]
    assert outcome.imported == ["data/raw/uaic/info/2018/math/subject/Subiect_Adm_Matematica-2018.pdf"]
    assert list(outcome.skipped.values()) == ["matches exclude_patterns"]
    assert again.imported == [] and len(again.unchanged) == 1
    entry = json.loads((project_root / "reports/download_manifest.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert entry["source_page"] == "manual" and entry["url"].startswith("manual:FII-MATE.zip!/")
