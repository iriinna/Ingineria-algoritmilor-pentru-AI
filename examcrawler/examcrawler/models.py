"""Pydantic v2 schemas for every artifact the pipeline persists."""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

Subject = Literal["math", "physics", "programming"]
SUBJECTS: tuple[str, ...] = ("math", "physics", "programming")
Kind = Literal["subject", "results", "solution"]
ExtractorName = Literal["pymupdf", "pdfplumber", "ocr"]
ExamType = Literal["admission", "contest", "simulation", "practice"]

GENERAL_SUBJECT = "_general"

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _check_sha(value: str) -> str:
    if not _SHA256_RE.match(value):
        raise ValueError("expected a lowercase hex sha256 digest")
    return value


Sha256 = Annotated[str, AfterValidator(_check_sha)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PdfLink(_Strict):
    """A PDF link discovered on a university site, with inferred classification."""

    url: str
    text: str = ""
    year: int | None = None
    subject: str | None = None
    kind: Kind = "subject"
    found_on: str = ""
    method: Literal["static", "playwright", "direct", "archive"] = "static"


class ManifestEntry(_Strict):
    url: str
    path: str
    sha256: Sha256
    size: int
    content_type: str | None
    http_status: int
    fetched_at: str
    adapter: str
    kind: Kind
    year: int
    subject: str
    etag: str | None = None
    last_modified: str | None = None
    source_page: str | None = None


class CrawlFailure(_Strict):
    adapter: str
    url: str
    stage: str
    reason: str
    tried_at: str


class ExtractedPage(_Strict):
    page_no: int = Field(ge=1)
    text: str
    is_ocr: bool = False
    extractor: ExtractorName = "pymupdf"


class PdfMetadata(_Strict):
    title: str | None = None
    author: str | None = None
    created: str | None = None


class ExtractedDocument(_Strict):
    source_path: str
    sha256: Sha256
    extractor: ExtractorName
    pages: list[ExtractedPage]
    metadata: PdfMetadata = Field(default_factory=PdfMetadata)


class ExerciseDraft(_Strict):
    index: int = Field(ge=0)
    text: str
    subparts: list[str] = Field(default_factory=list)
    source_page: int = Field(ge=1)
    label: str | None = None
    group: str | None = None


class SourceFile(_Strict):
    path: str
    sha256: Sha256
    pages: int = Field(ge=0)


class ResultSourceFile(_Strict):
    path: str
    sha256: Sha256


class Results(_Strict):
    available: bool
    source_files: list[ResultSourceFile]
    raw_text_ref: str | None

    @model_validator(mode="after")
    def _consistent(self) -> "Results":
        if self.available and not self.source_files:
            raise ValueError("results.available=true requires at least one source file")
        if not self.available and (self.source_files or self.raw_text_ref is not None):
            raise ValueError("results.available=false requires empty source_files and raw_text_ref=null")
        return self


class Solution(_Strict):
    """Official solution or marking scheme of one exercise."""

    kind: Literal["worked", "rubric"]
    text: str = Field(min_length=1)
    source_file: str
    source_pages: list[int]
    # Set when the solution is written for the same question of another variant, whose options
    # are in a different order: e.g. "varianta 1, problema 7".
    reference: str | None = None


class Exercise(_Strict):
    id: str
    index: int = Field(ge=0)
    text: str = Field(min_length=1)
    subparts: list[str]
    source_file: str
    page: int = Field(ge=1)  # page of source_file where the exercise starts
    subject: Subject
    faculty: str | None
    year: int = Field(ge=1990, le=2100)
    exam_type: ExamType
    extraction: ExtractorName  # how the text of that page was obtained
    content_hash: Sha256
    near_dup_group: str | None
    # Copies in near_dup_group, this one included: also the dropped ones and other years/faculties.
    group_size: int = Field(ge=1)
    number: str | None = None
    group: str | None = None
    answer: str | None = None
    answer_source: str | None = None
    solution: Solution | None = None


class GroupMember(_Strict):
    """One line of data/dataset/members.jsonl: an extracted exercise, kept or dropped."""

    uid: str
    near_dup_group: str
    group_size: int = Field(ge=1)
    # The exercise kept in the dataset for this one (itself when is_representative).
    representative_id: str
    is_representative: bool
    match_type: Literal["exact", "near"] | None
    similarity: float | None
    university: str
    faculty: str | None
    subject: Subject
    year: int
    exam_type: ExamType
    source_file: str
    page: int = Field(ge=1)
    index: int = Field(ge=0)
    extraction: ExtractorName
    text: str = Field(min_length=1)
    subparts: list[str]
    answer: str | None

    @model_validator(mode="after")
    def _consistent(self) -> "GroupMember":
        if self.is_representative != (self.match_type is None) or self.is_representative != (self.similarity is None):
            raise ValueError("match_type and similarity are set exactly for dropped copies")
        return self


class DatasetMetadata(_Strict):
    crawled_at: str
    extractor: ExtractorName
    parser_version: str
    exercise_count: int = Field(ge=0)
    duplicates_removed: int = Field(ge=0)


class DatasetDocument(_Strict):
    university: str
    faculty: str | None
    subject: Subject
    year: int = Field(ge=1990, le=2100)
    source_urls: list[str]
    source_files: list[SourceFile]
    results: Results
    exercises: list[Exercise]
    metadata: DatasetMetadata

    @model_validator(mode="after")
    def _consistent(self) -> "DatasetDocument":
        if self.metadata.exercise_count != len(self.exercises):
            raise ValueError("metadata.exercise_count must equal len(exercises)")
        ids = [ex.id for ex in self.exercises]
        if len(ids) != len(set(ids)):
            raise ValueError("exercise ids must be unique")
        for ex in self.exercises:
            if ex.subject != self.subject:
                raise ValueError(f"exercise {ex.id} subject {ex.subject!r} != document subject {self.subject!r}")
            if (ex.year, ex.faculty) != (self.year, self.faculty):
                raise ValueError(f"exercise {ex.id} year/faculty differ from the document's")
        return self


class RemovedItem(_Strict):
    kept_id: str
    removed_id: str
    removed_text_hash: str
    removed_source_file: str
    removed_index: int
    reason: Literal["exact", "near"]
    scope: Literal["within_pdf", "within_bucket"]
    similarity: float


class BucketReport(_Strict):
    key: str
    before: int
    after: int
    removed: list[RemovedItem]


class CrossGroup(_Strict):
    group: str
    members: list[str]
    buckets: list[str]


class DedupTotals(_Strict):
    before: int = 0
    after: int = 0
    removed: int = 0


class DedupReport(_Strict):
    threshold: float
    buckets: list[BucketReport]
    cross_bucket_groups: list[CrossGroup]
    totals: DedupTotals
