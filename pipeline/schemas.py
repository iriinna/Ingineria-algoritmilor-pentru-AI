"""T0.6: the JSON Schemas (Draft 2020-12) of the published files.

Usage: python -m pipeline.schemas        # write schemas/*.schema.json
"""

from __future__ import annotations

import argparse
from typing import Any

from pipeline.common import REPO, write_json
from pipeline.labels import DIFFICULTIES, ITEM_TYPES, TOPICS

SCHEMAS = REPO / "schemas"
UNIVERSITIES = ["UBB", "UniBuc", "UPB", "UTCN", "UAIC", "ASE"]
_ALL_TOPICS = [t for topics in TOPICS.values() for t in topics]


def _null(kind: str, **more: Any) -> dict[str, Any]:
    return {"type": [kind, "null"], **more}


def _object(title: str, properties: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": title,
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
        **more,
    }


_YEAR = _null("integer", minimum=1990, maximum=2026)
_CORPUS = {
    "id": {"type": "string", "minLength": 1},
    "text": {"type": "string", "minLength": 1},
    "subject": {"enum": ["math", "informatics"]},
    "university": {"enum": UNIVERSITIES},
    "faculty": _null("string"),
    "year": _YEAR,
    "exam_type": {"enum": ["admission", "mock"]},
    "source_url": _null("string", pattern="^https?://"),
    "doc_file": {"type": "string", "pattern": r"\.pdf$"},
    "page": _null("integer", minimum=1),
    "extraction": {"enum": ["text", "ocr", "manual"]},
    "has_options": {"type": "boolean"},
    "options": {"type": ["array", "null"], "items": {"type": "string"}, "minItems": 3},
    "answer": _null("string"),
    "solution": _null("string"),
    "points": _null("number", minimum=0, multipleOf=0.25),
    "near_dup_group": _null("string"),
    "group_size": {"type": "integer", "minimum": 1},
    "group_universities": {"type": "array", "items": {"enum": UNIVERSITIES}, "minItems": 1, "uniqueItems": True},
}
_LABELS = {
    "topic": {"enum": [*_ALL_TOPICS, None]},
    "item_type": {"enum": [*ITEM_TYPES, None]},
    "difficulty": {"enum": [*DIFFICULTIES, None]},
}
# A topic must belong to the item's subject.
_TOPIC_OF_SUBJECT = [
    {
        "if": {"properties": {"subject": {"const": subject}}},
        "then": {"properties": {"topic": {"enum": [*topics, None]}}},
    }
    for subject, topics in TOPICS.items()
]
_OPTIONS_RULE = {
    "if": {"properties": {"has_options": {"const": True}}},
    "then": {"properties": {"options": {"type": "array"}}},
    "else": {"properties": {"options": {"type": "null"}}},
}

ALL = {
    "corpus": _object("RO-Admitere corpus item", _CORPUS, allOf=[_OPTIONS_RULE]),
    "dup_members": _object(
        "Duplicate removed from the corpus",
        {
            "id": {"type": "string", "minLength": 1},
            "text": {"type": "string", "minLength": 1},
            "university": {"enum": UNIVERSITIES},
            "year": _YEAR,
            "doc_file": {"type": "string", "pattern": r"\.pdf$"},
            "near_dup_group": {"type": "string"},
            "kept_id": {"type": "string"},
            "similarity_to_kept": {"type": "number", "minimum": 0, "maximum": 1},
        },
    ),
    "answers": _object(
        "Answer or solution linked to a corpus item",
        {
            "id": {"type": "string"},
            "answer": _null("string"),
            "solution": _null("string"),
            "answer_source_file": {"type": "string"},
        },
    ),
    "annotated": _object(
        "RO-Admitere annotated item",
        {
            **_CORPUS,
            **_LABELS,
            "label_source": {"const": "llm"},
        },
        allOf=[_OPTIONS_RULE, *_TOPIC_OF_SUBJECT],
    ),
}


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    for name, schema in ALL.items():
        write_json(SCHEMAS / f"{name}.schema.json", schema)
        print(f"schemas/{name}.schema.json")


if __name__ == "__main__":
    main()
