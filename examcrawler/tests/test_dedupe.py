from __future__ import annotations

from examcrawler.config import DedupeSettings
from examcrawler.dedupe.deduper import DedupItem, Deduper, content_hash, jaccard, shingles

BASE = (
    "Se consideră funcția f definită pe mulțimea numerelor reale prin f de x egal cu x la pătrat "
    "minus patru x plus trei. Calculați valoarea funcției în punctul doi și determinați "
    "intervalele de monotonie ale funcției pe întreaga axă reală, apoi aflați minimul funcției"
)
NEAR = BASE.replace("aflați minimul funcției", "aflați minimul acesteia")
OTHER = "Scrieți un program care citește un număr natural n și afișează suma cifrelor sale pare."
OTHER2 = "Determinați matricea inversă a matricei A pentru valoarea parametrului real a egal cu unu."


def item(uid: str, text: str, bucket: str = "x/math/2023", source: str = "a.pdf", index: int = 1) -> DedupItem:
    return DedupItem(uid=uid, bucket=bucket, source_file=source, source_page=1, index=index, text=text)


def test_content_hash_is_normalized() -> None:
    assert content_hash("Calculați  x²!") == content_hash("calculati x²")
    assert content_hash("a", ["b) c"]) != content_hash("a")


def test_exact_duplicates_removed() -> None:
    buckets = {"x/math/2023": [item("a#1", BASE, index=1), item("a#2", BASE.upper(), index=2)]}
    result = Deduper(DedupeSettings()).run(buckets)
    assert [i.uid for i in result.kept["x/math/2023"]] == ["a#1"]
    report = result.bucket_reports[0]
    assert (report.before, report.after) == (2, 1)
    removed = report.removed[0]
    assert removed.kept_id == "a#1" and removed.reason == "exact" and removed.scope == "within_pdf"


def test_near_duplicate_pair_collapsed_distinct_pair_kept() -> None:
    similarity = jaccard(shingles(BASE, 3), shingles(NEAR, 3))
    assert 0.85 <= similarity < 1.0
    buckets = {
        "x/math/2023": [
            item("a#1", BASE, source="a.pdf", index=1),
            item("b#1", NEAR, source="b.pdf", index=1),
            item("b#2", OTHER, source="b.pdf", index=2),
            item("b#3", OTHER2, source="b.pdf", index=3),
        ]
    }
    result = Deduper(DedupeSettings(near_dup_threshold=0.85)).run(buckets)
    kept = [i.uid for i in result.kept["x/math/2023"]]
    assert kept == ["a#1", "b#2", "b#3"]
    removed = result.bucket_reports[0].removed
    assert len(removed) == 1
    assert removed[0].reason == "near" and removed[0].kept_id == "a#1" and removed[0].scope == "within_bucket"
    assert removed[0].similarity == round(similarity, 4)
    assert result.groups["b#1"] == result.groups["a#1"]
    assert result.groups["b#2"] != result.groups["b#3"]


def test_global_pass_tags_cross_bucket_without_removing() -> None:
    buckets = {
        "x/math/2022": [item("y22#1", BASE, bucket="x/math/2022", source="y22.pdf")],
        "x/math/2023": [item("y23#1", BASE, bucket="x/math/2023", source="y23.pdf")],
    }
    result = Deduper(DedupeSettings()).run(buckets)
    assert len(result.kept["x/math/2022"]) == 1 and len(result.kept["x/math/2023"]) == 1
    assert result.groups["y22#1"] == result.groups["y23#1"]
    assert len(result.cross_groups) == 1
    assert result.cross_groups[0].buckets == ["x/math/2022", "x/math/2023"]


def test_deterministic() -> None:
    buckets = {"x/math/2023": [item("b#1", NEAR, source="b.pdf"), item("a#1", BASE, source="a.pdf")]}
    first = Deduper(DedupeSettings()).run(buckets)
    second = Deduper(DedupeSettings()).run({k: list(reversed(v)) for k, v in buckets.items()})
    assert [r.model_dump() for r in first.bucket_reports] == [r.model_dump() for r in second.bucket_reports]
    assert first.groups == second.groups
    assert [i.uid for i in first.kept["x/math/2023"]] == ["a#1"]
