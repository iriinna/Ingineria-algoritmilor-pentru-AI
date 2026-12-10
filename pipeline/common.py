"""Paths, JSONL files, the numbers file, similarity and confidence intervals shared by every step."""

from __future__ import annotations

import json
import math
import os
import random
import re
import sys
import unicodedata
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from examcrawler.dedupe.deduper import jaccard, shingles
from examcrawler.normalize.text import canonical_for_hash

SEED = 42
REPO = Path(__file__).resolve().parents[1]
# RO_ADMITERE_HOME points every step at another working copy of the data (used to rehearse
# steps without touching the real files).
ROOT = Path(os.environ.get("RO_ADMITERE_HOME", REPO))
DATA = ROOT / "data"
REPORTS = ROOT / "reports"
FIGURES = REPORTS / "figures"
ANNOTATION = ROOT / "annotation"
CONFIG = ROOT / "config"
CRAWLER = REPO / "examcrawler"
RAW = REPO / "data" / "raw"
if not RAW.is_dir():
    RAW = CRAWLER / "data" / "raw"

CORPUS = DATA / "corpus.jsonl"
DUP_MEMBERS = DATA / "dup_members.jsonl"
ANSWERS = DATA / "answers.jsonl"
ANNOTATED = DATA / "annotated.jsonl"
NUMBERS = REPORTS / "datasheet_numbers.json"

DUP_THRESHOLD = 0.85  # similarity from which two items count as repeats of each other
SHINGLE_SIZE = 3  # examcrawler/config/settings.yaml, dedupe.shingle_size

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")


def full_text(item: dict[str, Any]) -> str:
    """The statement with its answer options. Texts read from a PDF already hold them; the items
    transcribed by hand keep them apart."""
    if item["extraction"] == "manual" and item["options"]:
        return item["text"] + "\n" + "\n".join(f"{letter}) {o}" for letter, o in zip("ABCDEF", item["options"]))
    return item["text"]


def set_seed(seed: int = SEED) -> None:
    random.seed(seed)
    np.random.seed(seed)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


_DIACRITICS = str.maketrans("ăâîșțşţĂÂÎȘȚŞŢ", "aaistst" "AAISTST")


def plain(text: str) -> str:
    """Romanian text without diacritics. For the reports only: the data keeps them."""
    return unicodedata.normalize("NFC", text).translate(_DIACRITICS)


def write_text(path: Path, text: str) -> None:
    if path.suffix == ".md":
        text = plain(text)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip("\n") + "\n", encoding="utf-8", newline="\n")


def write_json(path: Path, value: Any) -> None:
    write_text(path, json.dumps(value, ensure_ascii=False, indent=2))


def update_numbers(**values: Any) -> None:
    """Merge values into reports/datasheet_numbers.json."""
    current = json.loads(NUMBERS.read_text(encoding="utf-8")) if NUMBERS.exists() else {}
    current.update(values)
    write_json(NUMBERS, dict(sorted(current.items())))


def wilson(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """95% Wilson interval of a proportion."""
    if n == 0:
        return 0.0, 1.0
    p = k / n
    centre = p + z * z / (2 * n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    scale = 1 + z * z / n
    return max(0.0, (centre - half) / scale), min(1.0, (centre + half) / scale)


def rate(k: int, n: int) -> dict[str, Any]:
    low, high = wilson(k, n)
    return {"k": k, "n": n, "rate": round(k / n, 4) if n else None, "ci95": [round(low, 4), round(high, 4)]}


def fmt_rate(r: dict[str, Any]) -> str:
    if not r["n"]:
        return "n/a (0 items)"
    return f"{r['rate']:.1%} [{r['ci95'][0]:.1%}, {r['ci95'][1]:.1%}] ({r['k']}/{r['n']})"


_LATEX_COMMAND = re.compile(r"\\[a-zA-Z]+|\\.")


def strip_latex(text: str) -> str:
    return _LATEX_COMMAND.sub(" ", text.replace("$", " ")).replace("{", " ").replace("}", " ")


def shingle_set(text: str) -> set[str]:
    return shingles(text, SHINGLE_SIZE)


def similarity(a: str, b: str) -> float:
    """The deduper's similarity: exact Jaccard over word 3-shingles of the normalised text."""
    return jaccard(shingle_set(a), shingle_set(b))


def similar_pairs(left: Sequence[set[str]], right: Sequence[set[str]], threshold: float) -> Iterable[tuple[int, int, float]]:
    """Every (i, j, similarity) with similarity >= threshold, through an inverted index (exact, no LSH)."""
    index: dict[str, list[int]] = {}
    for j, sh in enumerate(right):
        for s in sh:
            index.setdefault(s, []).append(j)
    for i, sh in enumerate(left):
        common: dict[int, int] = {}
        for s in sh:
            for j in index.get(s, ()):
                common[j] = common.get(j, 0) + 1
        for j, c in sorted(common.items()):
            sim = c / (len(sh) + len(right[j]) - c)
            if sim >= threshold:
                yield i, j, sim


def md_table(header: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    def cell(v: Any) -> str:
        return str(v).replace("|", "\\|").replace("\n", " ")

    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(cell(v) for v in row) + " |" for row in rows]
    return "\n".join(out)


def normalise(text: str) -> str:
    return canonical_for_hash(text)


def stratified_sizes(counts: dict[str, int], total: int, minimum: int = 0) -> dict[str, int]:
    """Sample sizes proportional to the counts (largest remainders), at least `minimum` each (or
    everything, when a group is smaller)."""
    total = min(total, sum(counts.values()))
    sizes: dict[str, int] = {}
    left = dict(counts)
    while True:
        room = total - sum(sizes.values())
        whole = sum(left.values())
        small = {k: min(minimum, n) for k, n in left.items() if room * n / whole < min(minimum, n)}
        if not small:
            break
        sizes.update(small)
        for k in small:
            del left[k]
    exact = {k: room * n / whole for k, n in left.items()}
    sizes.update({k: int(v) for k, v in exact.items()})
    for k in sorted(exact, key=lambda k: (int(exact[k]) - exact[k], k))[: total - sum(sizes.values())]:
        sizes[k] += 1
    return {k: sizes[k] for k in counts}


def stratified_sample(items: Sequence[dict[str, Any]], total: int, minimum: int = 0) -> list[dict[str, Any]]:
    """Random sample stratified by university, seed 42, in random order."""
    rng = random.Random(SEED)
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in sorted(items, key=lambda i: i["id"]):
        groups.setdefault(item["university"], []).append(item)
    sizes = stratified_sizes({u: len(groups[u]) for u in sorted(groups)}, total, minimum)
    chosen = [item for u, n in sizes.items() for item in rng.sample(groups[u], n)]
    rng.shuffle(chosen)
    return chosen
