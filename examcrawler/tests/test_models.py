from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from examcrawler.config import SubjectMapper, fold_text
from examcrawler.models import DatasetDocument

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "dataset_sample.json"


def load_example() -> dict[str, Any]:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_example_dataset_validates() -> None:
    document = DatasetDocument.model_validate(load_example())
    assert document.subject in {"math", "physics", "programming"}
    assert document.metadata.exercise_count == len(document.exercises)


def test_rejects_unknown_subject() -> None:
    data = load_example()
    data["subject"] = "chemistry"
    with pytest.raises(ValidationError):
        DatasetDocument.model_validate(data)


def test_rejects_unknown_exercise_subject() -> None:
    data = load_example()
    data["exercises"][0]["subject"] = "biology"
    with pytest.raises(ValidationError):
        DatasetDocument.model_validate(data)


@pytest.mark.parametrize("key", ["university", "faculty", "subject", "year", "source_urls", "results", "exercises", "metadata"])
def test_rejects_missing_top_level_keys(key: str) -> None:
    data = load_example()
    del data[key]
    with pytest.raises(ValidationError):
        DatasetDocument.model_validate(data)


def test_rejects_missing_exercise_key_and_extra_keys() -> None:
    data = load_example()
    broken = copy.deepcopy(data)
    del broken["exercises"][0]["content_hash"]
    with pytest.raises(ValidationError):
        DatasetDocument.model_validate(broken)
    extra = copy.deepcopy(data)
    extra["unexpected"] = 1
    with pytest.raises(ValidationError):
        DatasetDocument.model_validate(extra)


def test_results_consistency() -> None:
    data = load_example()
    data["results"] = {"available": False, "source_files": [], "raw_text_ref": "x.json"}
    with pytest.raises(ValidationError):
        DatasetDocument.model_validate(data)
    data["results"] = {"available": True, "source_files": [], "raw_text_ref": None}
    with pytest.raises(ValidationError):
        DatasetDocument.model_validate(data)


def test_exercise_count_must_match() -> None:
    data = load_example()
    data["metadata"]["exercise_count"] += 1
    with pytest.raises(ValidationError):
        DatasetDocument.model_validate(data)


def test_subject_mapper() -> None:
    mapper = SubjectMapper(
        aliases={
            "math": ["matematică", "analiză matematică", "algebră"],
            "physics": ["fizică"],
            "programming": ["informatică", "programare"],
        }
    )
    assert mapper.canonicalize("Subiect Analiză Matematică 2023") == "math"
    assert mapper.canonicalize("FIZICA.pdf") == "physics"
    assert mapper.canonicalize("subiect_informatica_2022") == "programming"
    assert mapper.canonicalize("Facultatea de Matematică și Informatică") is None
    assert mapper.canonicalize("Regulament") is None
    assert fold_text("Analiză_Matematică") == "analiza matematica"
