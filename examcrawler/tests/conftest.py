"""Shared fixtures. Everything runs offline: HTTP is mocked with respx, the project root is a tmp dir."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"
MOCK_HOST = "https://mock-univ.test"


@pytest.fixture()
def project_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A throwaway project root with the real config/ and test-friendly settings."""
    root = tmp_path / "project"
    shutil.copytree(REPO_ROOT / "config", root / "config")
    settings_path = root / "config" / "settings.yaml"
    settings = yaml.safe_load(settings_path.read_text(encoding="utf-8"))
    settings["http"]["rate_limit_seconds"] = 0
    settings["http"]["max_retries"] = 2
    settings["extraction"]["ocr_enabled"] = False
    settings["crawl"]["js_fallback"] = False
    settings_path.write_text(yaml.safe_dump(settings, allow_unicode=True), encoding="utf-8")
    monkeypatch.setenv("EXAMCRAWLER_HOME", str(root))
    return root


@pytest.fixture()
def mock_adapter_config(project_root: Path) -> Path:
    """Point the ``ubb`` adapter at the mocked host (the real YAML is replaced in the tmp root only)."""
    path = project_root / "config" / "adapters" / "ubb.yaml"
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    config["base_urls"] = [f"{MOCK_HOST}/"]
    config["landing_pages"] = {
        "subjects": [f"{MOCK_HOST}/admitere/subiecte/"],
        "results": [f"{MOCK_HOST}/admitere/rezultate/"],
    }
    path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


@pytest.fixture()
def sample_pdf_bytes() -> bytes:
    return (FIXTURES / "sample_subject.pdf").read_bytes()


@pytest.fixture()
def sample_text() -> str:
    return (FIXTURES / "sample_subject.txt").read_text(encoding="utf-8")
