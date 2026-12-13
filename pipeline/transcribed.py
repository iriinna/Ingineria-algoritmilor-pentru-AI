"""T0.8: the hand-transcribed FMI items in the corpus schema, and their crawled copies."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import runpy
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from pipeline.common import DUP_THRESHOLD, RAW, REPO, REPORTS, md_table, shingle_set, similarity, strip_latex, write_text

SOURCE_DIR = REPO / "dataset" / "unibuc_admitere_fmi"
SUBJECTS = {"Matematică": "math", "Informatică": "informatics"}


def build_transcribed() -> tuple[list[dict[str, Any]], list[str], dict[str, Any]]:
    """(items, validation errors, JSON Schema) from src/build.py, which holds the transcriptions."""
    src = str(REPO / "src")
    sys.path.insert(0, src)
    argv, sys.argv = sys.argv, ["build.py"]
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            module = runpy.run_path(str(REPO / "src" / "build.py"), run_name="transcribed_build")
    finally:
        sys.argv = argv
        sys.path.remove(src)
    return module["items"], module["checks"](), module["SCHEMA"]


def draft_failures(schema: dict[str, Any]) -> list[tuple[str, str]]:
    """(item or file, reason) for every 2022 draft item that does not pass the validation."""
    import jsonschema

    path = SOURCE_DIR / "dataset_2022_V2.json"
    text = path.read_text(encoding="utf-8")
    out = []
    try:
        json.loads(text)
    except ValueError as exc:
        out.append((path.name, f"not valid JSON ({exc})"))
        text = re.sub(r",(\s*[\]}])", r"\1", text)
    validator = jsonschema.Draft7Validator(schema)
    for item in json.loads(text):
        errors = [e.message for e in validator.iter_errors(item)]
        if errors:
            out.append((item["id"], "; ".join(errors)))
    return out


def _doc_file(name: str, year: int, subject: str) -> str:
    """The split PDF in data/raw/ that holds the transcribed item's page."""
    folder = {"math": "math", "informatics": "programming"}[subject]
    rel = f"unibuc/fmi/{year}/{folder}/subject/{year}_{Path(name).stem}_{folder}.pdf"
    if not (RAW / rel).is_file():
        raise FileNotFoundError(RAW / rel)
    return rel


def _commas(text: str) -> str:
    """s and t with comma below, like the crawled items, in place of the cedilla."""
    return text.translate(str.maketrans("şţŞŢ", "șțȘȚ"))


def transcribed_rows(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for it in items:
        subject = SUBJECTS[it["disciplina"]]
        options = [_commas(it["optiuni"][k]) for k in "ABCD"] if it["optiuni"] else None
        rows.append(
            {
                "id": f"unibuc-{it['id']}",
                "text": "\n\n".join(_commas(t) for t in (it["context"], it["enunt_latex"]) if t),
                "subject": subject,
                "university": "UniBuc",
                "faculty": "FMI",
                "year": it["an"],
                "exam_type": "admission",
                "source_url": None,
                "doc_file": _doc_file(it["sursa_pdf"], it["an"], subject),
                "page": None,
                "extraction": "manual",
                "has_options": options is not None,
                "options": options,
                "answer": it["raspuns_corect"],
                "solution": _commas(it["barem"]) if it["barem"] else None,
                "points": it["punctaj"],
                "near_dup_group": None,
                "group_size": 1,
                "group_universities": ["UniBuc"],
                "_number": it["numar_item"],
                "_statement": _commas(it["enunt_latex"]),
            }
        )
    return rows


def _forms(transcribed: dict[str, Any]) -> list[str]:
    options = " ".join(f"{k}) {v}" for k, v in zip("ABCD", transcribed["options"] or []))
    return [strip_latex(t) for s in (transcribed["text"], transcribed["_statement"]) for t in (s, f"{s} {options}")]


def merge_transcribed(
    transcribed: list[dict[str, Any]], crawled: list[dict[str, Any]], removed: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Drop the crawled copies of the transcribed items: (corpus items, duplicates, matches).

    A copy has similarity >= 0.85 after stripping LaTeX, or is the same question of the same paper
    (multiple-choice papers: same file and number). It becomes a duplicate of the transcribed item, which
    inherits its group and URL."""
    pool = [c for c in crawled if c["university"] == "UniBuc"]
    shingles = {c["id"]: shingle_set(strip_latex(c["text"])) for c in pool}
    taken: dict[str, tuple[float, str, str]] = {}  # crawled id -> (similarity, kept id, rule)
    for g in transcribed:
        forms = [shingle_set(t) for t in _forms(g)]
        for c in pool:
            if c["year"] != g["year"] or c["subject"] != g["subject"]:
                continue
            sh = shingles[c["id"]]
            sim = max(len(f & sh) / len(f | sh) if f | sh else 0.0 for f in forms)
            same_place = g["options"] is not None and c["doc_file"] == g["doc_file"] and c["_number"] == g["_number"]
            if sim >= DUP_THRESHOLD or same_place:
                rule = "position" if sim < DUP_THRESHOLD else "similarity"
                best = taken.get(c["id"])
                if best is None or sim > best[0]:
                    taken[c["id"]] = (sim, g["id"], rule)

    by_id = {g["id"]: g for g in transcribed}
    copies: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in pool:
        if c["id"] in taken:
            copies[taken[c["id"]][1]].append(c)
    kept = [c for c in crawled if c["id"] not in taken]
    removed = [dict(r) for r in removed]
    matches = []
    for kept_id, dropped in copies.items():
        g = by_id[kept_id]
        groups = [c["near_dup_group"] for c in dropped if c["near_dup_group"]]
        group = groups[0] if groups else f"grp_{kept_id.lower()}"
        g["near_dup_group"] = group
        g["source_url"] = next((c["source_url"] for c in dropped if c["source_url"]), None)
        g["page"] = next((c["page"] for c in dropped if c["doc_file"] == g["doc_file"]), None)
        for row in [*kept, *removed]:
            if row["near_dup_group"] in groups:
                row["near_dup_group"] = group
        for c in dropped:
            sim, _kept, rule = taken[c["id"]]
            matches.append({"kept_id": kept_id, "crawled_id": c["id"], "similarity": round(sim, 4), "rule": rule})
            for r in removed:
                if r["kept_id"] == c["id"]:
                    r["kept_id"] = kept_id
                    r["similarity_to_kept"] = round(max(similarity(t, strip_latex(r["text"])) for t in _forms(g)), 4)
            removed.append(
                {
                    **{k: c[k] for k in ("id", "text", "university", "year", "doc_file")},
                    "near_dup_group": group,
                    "kept_id": kept_id,
                    "similarity_to_kept": round(sim, 4),
                }
            )
    return [*transcribed, *kept], removed, matches


def regroup(items: list[dict[str, Any]], removed: list[dict[str, Any]]) -> None:
    """Recompute group_size and group_universities after items moved between groups."""
    members: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in [*items, *removed]:
        if row["near_dup_group"]:
            members[row["near_dup_group"]].append(row)
    for item in items:
        group = members.get(item["near_dup_group"] or "", [item])
        item["group_size"] = len(group)
        item["group_universities"] = sorted({g["university"] for g in group})


def write_excluded(schema: dict[str, Any]) -> int:
    failures = draft_failures(schema)
    items = [f for f in failures if not f[0].endswith(".json")]
    write_text(
        REPORTS / "transcribed_excluded.md",
        "# Transcribed drafts excluded from the corpus\n\n"
        "Items of `dataset/unibuc_admitere_fmi/dataset_2022_V2.json` that fail the validation of `src/build.py`.\n\n"
        + md_table(["Item", "Reason"], failures),
    )
    return len(items)


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    items, errors, _schema = build_transcribed()
    print(f"transcribed items: {len(items)}, validation errors: {len(errors)}")
    for error in errors:
        print(" ", error)


if __name__ == "__main__":
    main()
