"""Configuration layer: settings.yaml, subject_map.yaml and per-adapter YAMLs."""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from examcrawler.models import SUBJECTS, ExamType, Subject

ENV_HOME = "EXAMCRAWLER_HOME"


class HttpSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_agent: str = "examcrawler/1.0 (+https://example.org; contact: you@example.org)"
    rate_limit_seconds: float = Field(default=1.5, ge=0)
    connect_timeout: float = 10.0
    read_timeout: float = 60.0
    max_retries: int = Field(default=5, ge=1)
    respect_robots: bool = True
    max_pdf_bytes: int = 50 * 1024 * 1024


class CrawlSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_depth: int = Field(default=1, ge=0)
    max_pages_per_adapter: int = Field(default=60, ge=1)
    js_fallback: bool = True


class ExtractionSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ocr_enabled: bool = True
    ocr_min_chars_per_page: int = 50
    ocr_dpi: int = 300
    ocr_languages: str = "ron+eng"
    ocr_min_text_density: float = 0.0005
    pdfplumber_fallback: bool = True
    annotate_math: bool = False


class NormalizationSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    header_footer_min_page_ratio: float = 0.6
    header_footer_zone_ratio: float = 0.1
    boilerplate_patterns: list[str] = Field(default_factory=list)

    @field_validator("boilerplate_patterns")
    @classmethod
    def _compile_check(cls, value: list[str]) -> list[str]:
        for pattern in value:
            re.compile(pattern)
        return value


class DedupeSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    near_dup_threshold: float = Field(default=0.85, gt=0, le=1)
    # Kept items this similar share a near_dup_group even when near_dup_threshold is higher.
    link_threshold: float = Field(default=0.85, gt=0, le=1)
    minhash_num_perm: int = 128
    shingle_size: int = Field(default=3, ge=1)
    minhash_seed: int = 1


class PathSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_dir: str = "data"
    logs_dir: str = "logs"
    reports_dir: str = "reports"


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    http: HttpSettings = Field(default_factory=HttpSettings)
    crawl: CrawlSettings = Field(default_factory=CrawlSettings)
    extraction: ExtractionSettings = Field(default_factory=ExtractionSettings)
    normalization: NormalizationSettings = Field(default_factory=NormalizationSettings)
    dedupe: DedupeSettings = Field(default_factory=DedupeSettings)
    paths: PathSettings = Field(default_factory=PathSettings)


class SelectorConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    year_regex: str = r"\b(20[0-2][0-9])\b"
    year_links: str | None = None
    subject_links: str | None = None
    pdf_links: str = "a[href$='.pdf'], a[href$='.PDF']"
    results_links: str | None = None

    @field_validator("year_regex")
    @classmethod
    def _regex_has_group(cls, value: str) -> str:
        if re.compile(value).groups < 1:
            raise ValueError("year_regex must contain one capturing group for the year")
        return value


class DirectPdf(BaseModel):
    """A PDF known by URL (no landing page lists it), with its classification given explicitly."""

    model_config = ConfigDict(extra="forbid")

    url: str
    year: int = Field(ge=1990, le=2100)
    subject: Subject
    kind: Literal["subject", "results"] = "subject"
    label: str = ""


class SubjectRule(BaseModel):
    """Regex (case-insensitive) tried on the link URL, text and context before the subject map."""

    model_config = ConfigDict(extra="forbid")

    pattern: str
    subject: Subject

    @field_validator("pattern")
    @classmethod
    def _compile(cls, value: str) -> str:
        re.compile(value, re.IGNORECASE)
        return value


class AdapterConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    university: str
    university_slug: str
    faculty: str | None = None
    faculty_slug: str | None = None
    # exam_type of PDFs whose file name and source page do not tell (see dataset/exam_type.py)
    exam_type: ExamType = "admission"
    base_urls: list[str]
    landing_pages: dict[str, list[str]]
    fallback_landing_pages: list[str] = Field(default_factory=list)
    direct_pdfs: list[DirectPdf] = Field(default_factory=list)
    selectors: SelectorConfig = Field(default_factory=SelectorConfig)
    results_keywords: list[str] = Field(default_factory=lambda: ["rezultat", "admisi", "respinsi"])
    exclude_patterns: list[str] = Field(default_factory=list)
    subject_rules: list[SubjectRule] = Field(default_factory=list)
    download_link_patterns: list[str] = Field(default_factory=list)
    follow_archives: bool = False
    requires_js: bool = False
    known_unknowns: list[str] = Field(default_factory=list)

    @field_validator("download_link_patterns")
    @classmethod
    def _check_extra_patterns(cls, value: list[str]) -> list[str]:
        for pattern in value:
            re.compile(pattern, re.IGNORECASE)
        return value

    @field_validator("landing_pages", mode="before")
    @classmethod
    def _listify(cls, value: Any) -> dict[str, list[str]]:
        if not isinstance(value, dict):
            raise ValueError("landing_pages must be a mapping")
        out: dict[str, list[str]] = {}
        for key, item in value.items():
            if item is None:
                out[str(key)] = []
            elif isinstance(item, str):
                out[str(key)] = [item]
            else:
                out[str(key)] = [str(x) for x in item]
        return out

    @field_validator("exclude_patterns")
    @classmethod
    def _check_patterns(cls, value: list[str]) -> list[str]:
        for pattern in value:
            re.compile(pattern, re.IGNORECASE)
        return value

    @property
    def faculty_dir(self) -> str:
        return self.faculty_slug or "_"

    @property
    def id_prefix(self) -> str:
        return self.slug.replace("_", "-")


def fold_text(value: str) -> str:
    """Lowercase, NFKD-strip diacritics, and turn separators into spaces."""
    decomposed = unicodedata.normalize("NFKD", value)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    stripped = stripped.lower()
    stripped = re.sub(r"[_\-/+.%]+|%20", " ", stripped)
    return re.sub(r"\s+", " ", stripped).strip()


@dataclass
class SubjectMapper:
    """Maps free-form strings ("Analiza matematica", "informatica.pdf") to canonical subjects."""

    aliases: dict[Subject, list[str]]
    _patterns: list[tuple[re.Pattern[str], Subject, int]] = field(default_factory=list, init=False)

    def __post_init__(self) -> None:
        compiled: list[tuple[re.Pattern[str], Subject, int]] = []
        for subject, names in self.aliases.items():
            for name in names:
                folded = fold_text(name)
                if not folded:
                    continue
                pattern = re.compile(r"(?<![a-z0-9])" + re.escape(folded) + r"(?![a-z0-9])")
                compiled.append((pattern, subject, len(folded)))
        compiled.sort(key=lambda item: (-item[2], item[1], item[0].pattern))
        self._patterns = compiled

    def canonicalize(self, raw: str | None) -> Subject | None:
        """Return the canonical subject, or None if no alias matches or the match is ambiguous."""
        if not raw:
            return None
        folded = fold_text(raw)
        if folded in SUBJECTS:
            return folded  # type: ignore[return-value]
        found: set[Subject] = set()
        consumed: list[tuple[int, int]] = []
        for pattern, subject, _length in self._patterns:
            for match in pattern.finditer(folded):
                span = match.span()
                if any(span[0] >= a and span[1] <= b for a, b in consumed):
                    continue
                consumed.append(span)
                found.add(subject)
        if len(found) == 1:
            return next(iter(found))
        return None


def load_subject_map(root: Path) -> SubjectMapper:
    path = root / "config" / "subject_map.yaml"
    raw = _read_yaml(path)
    aliases: dict[Subject, list[str]] = {}
    for key, values in raw.items():
        if key not in SUBJECTS:
            raise ValueError(f"subject_map.yaml: unknown canonical subject {key!r}")
        aliases[cast(Subject, key)] = [str(v) for v in (values or [])]
    return SubjectMapper(aliases=aliases)


def _read_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a mapping at top level")
    return data


def find_project_root(start: Path | None = None) -> Path:
    """Resolve the project root: $EXAMCRAWLER_HOME, then the nearest parent with config/settings.yaml."""
    env = os.environ.get(ENV_HOME)
    if env:
        return Path(env).resolve()
    candidates = [start or Path.cwd()]
    candidates.append(Path(__file__).resolve().parent.parent)
    for candidate in candidates:
        current = candidate.resolve()
        for directory in [current, *current.parents]:
            if (directory / "config" / "settings.yaml").is_file():
                return directory
    return (start or Path.cwd()).resolve()


def load_settings(root: Path) -> Settings:
    path = root / "config" / "settings.yaml"
    if not path.is_file():
        return Settings()
    return Settings.model_validate(_read_yaml(path))


def adapter_config_path(root: Path, slug: str) -> Path:
    return root / "config" / "adapters" / f"{slug}.yaml"


def load_adapter_config(root: Path, slug: str) -> AdapterConfig:
    path = adapter_config_path(root, slug)
    config = AdapterConfig.model_validate(_read_yaml(path))
    if config.slug != slug:
        raise ValueError(f"{path}: slug {config.slug!r} does not match file name {slug!r}")
    return config


def load_all_adapter_configs(root: Path) -> dict[str, AdapterConfig]:
    directory = root / "config" / "adapters"
    configs: dict[str, AdapterConfig] = {}
    if not directory.is_dir():
        return configs
    for path in sorted(directory.glob("*.yaml")):
        configs[path.stem] = load_adapter_config(root, path.stem)
    return configs


@dataclass
class ProjectPaths:
    root: Path
    data: Path
    raw: Path
    extracted: Path
    dataset: Path
    logs: Path
    reports: Path

    @classmethod
    def from_settings(cls, root: Path, settings: Settings) -> "ProjectPaths":
        data = root / settings.paths.data_dir
        return cls(
            root=root,
            data=data,
            raw=data / "raw",
            extracted=data / "extracted",
            dataset=data / "dataset",
            logs=root / settings.paths.logs_dir,
            reports=root / settings.paths.reports_dir,
        )

    def ensure(self) -> None:
        for directory in (self.raw, self.extracted, self.dataset, self.logs, self.reports):
            directory.mkdir(parents=True, exist_ok=True)

    def rel(self, path: Path) -> str:
        """Project-relative POSIX path (stable across OSes, used in all JSON outputs)."""
        try:
            return path.resolve().relative_to(self.root.resolve()).as_posix()
        except ValueError:
            return path.resolve().as_posix()
