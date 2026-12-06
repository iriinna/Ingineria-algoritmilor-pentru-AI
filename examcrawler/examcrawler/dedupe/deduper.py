"""Exact (sha256) and near (MinHash/LSH, word shingles) deduplication.

Passes:
1. Per bucket (adapter/subject/year), in deterministic order: exact hash, then near-duplicate.
   The first occurrence is kept; every removal is mapped to the kept item. ``scope`` tells
   whether the copy came from the same PDF or another PDF in the bucket.
2. Global pass over all kept items, with ``link_threshold``: near-duplicate groups across buckets
   (e.g. a test reused in another year or shared by two faculties) and, when the removal threshold
   is higher, inside a bucket. Nothing is removed; every item gets a stable
   ``near_dup_group`` id shared by all members of its group.

Similarities reported are exact Jaccard values over shingle sets; MinHash/LSH only proposes
candidates, so results are deterministic and auditable.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from datasketch import MinHash, MinHashLSH

from examcrawler.config import DedupeSettings
from examcrawler.models import BucketReport, CrossGroup, RemovedItem
from examcrawler.normalize.text import canonical_for_hash


@dataclass
class DedupItem:
    uid: str
    bucket: str
    source_file: str
    source_page: int
    index: int
    text: str
    subparts: list[str] = field(default_factory=list)
    order_key: tuple[object, ...] = ()
    label: str | None = None
    group: str | None = None

    @property
    def full_text(self) -> str:
        return "\n".join([self.text, *self.subparts])


def content_hash(text: str, subparts: Sequence[str] = ()) -> str:
    canonical = canonical_for_hash("\n".join([text, *subparts]))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def shingles(text: str, size: int) -> set[str]:
    tokens = canonical_for_hash(text).split()
    if not tokens:
        return set()
    if len(tokens) < size:
        return {" ".join(tokens)}
    return {" ".join(tokens[i : i + size]) for i in range(len(tokens) - size + 1)}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    union = len(a | b)
    return len(a & b) / union if union else 0.0


_SHARED_STATEMENT_RE = re.compile(r"^\s*(?:Problemele|Exercițiile)\s+\d+.*$", re.M)


def same_block(a: DedupItem, b: DedupItem) -> bool:
    """Two questions of one paper on the same shared statement ("Problemele 58. si 59. se refera la
    ..."): the statement is repeated in both, so they look alike without being copies."""
    if a.source_file != b.source_file:
        return False
    first, second = _SHARED_STATEMENT_RE.search(a.text), _SHARED_STATEMENT_RE.search(b.text)
    return bool(first and second and first.group() == second.group())


@dataclass
class DedupResult:
    kept: dict[str, list[DedupItem]]
    removed: dict[str, list[tuple[DedupItem, DedupItem, str, float]]]
    hashes: dict[str, str]
    groups: dict[str, str]
    bucket_reports: list[BucketReport]
    cross_groups: list[CrossGroup]

    def __post_init__(self) -> None:
        self._sizes = Counter(self.groups.values())

    def group_size(self, uid: str) -> int:
        """Copies in the item's group across all buckets, removed ones included."""
        return self._sizes[self.groups[uid]]


class Deduper:
    def __init__(self, settings: DedupeSettings) -> None:
        self.settings = settings
        self.threshold = settings.near_dup_threshold
        self.link_threshold = min(settings.link_threshold, self.threshold)
        self.lsh_threshold = max(0.3, self.link_threshold - 0.15)

    def _minhash(self, items: Iterable[str]) -> MinHash:
        mh = MinHash(num_perm=self.settings.minhash_num_perm, seed=self.settings.minhash_seed)
        for shingle in sorted(items):
            mh.update(shingle.encode("utf-8"))
        return mh

    def _new_lsh(self) -> MinHashLSH:
        return MinHashLSH(threshold=self.lsh_threshold, num_perm=self.settings.minhash_num_perm)

    def run(self, buckets: dict[str, list[DedupItem]]) -> DedupResult:
        size = self.settings.shingle_size
        hashes: dict[str, str] = {}
        shingle_sets: dict[str, set[str]] = {}
        minhashes: dict[str, MinHash] = {}
        kept: dict[str, list[DedupItem]] = {}
        removed: dict[str, list[tuple[DedupItem, DedupItem, str, float]]] = {}
        reports: list[BucketReport] = []

        for key in sorted(buckets):
            items = sorted(buckets[key], key=lambda it: (it.order_key, it.source_file, it.index))
            by_hash: dict[str, DedupItem] = {}
            by_uid: dict[str, DedupItem] = {}
            lsh = self._new_lsh()
            bucket_kept: list[DedupItem] = []
            bucket_removed: list[tuple[DedupItem, DedupItem, str, float]] = []
            for item in items:
                digest = content_hash(item.text, item.subparts)
                hashes[item.uid] = digest
                sh = shingles(item.full_text, size)
                shingle_sets[item.uid] = sh
                if digest in by_hash:
                    bucket_removed.append((item, by_hash[digest], "exact", 1.0))
                    continue
                mh = self._minhash(sh)
                minhashes[item.uid] = mh
                best: tuple[float, DedupItem] | None = None
                for candidate_uid in sorted(lsh.query(mh)):
                    candidate = by_uid[candidate_uid]
                    similarity = jaccard(sh, shingle_sets[candidate_uid])
                    if same_block(item, candidate):
                        continue
                    if similarity >= self.threshold and (best is None or similarity > best[0]):
                        best = (similarity, candidate)
                if best is not None:
                    bucket_removed.append((item, best[1], "near", round(best[0], 4)))
                    continue
                by_hash[digest] = item
                by_uid[item.uid] = item
                lsh.insert(item.uid, mh)
                bucket_kept.append(item)
            kept[key] = bucket_kept
            removed[key] = bucket_removed
            reports.append(
                BucketReport(
                    key=key,
                    before=len(items),
                    after=len(bucket_kept),
                    removed=[
                        RemovedItem(
                            kept_id=kept_item.uid,
                            removed_id=dup.uid,
                            removed_text_hash=hashes[dup.uid],
                            removed_source_file=dup.source_file,
                            removed_index=dup.index,
                            reason=reason,  # type: ignore[arg-type]
                            scope="within_pdf" if dup.source_file == kept_item.source_file else "within_bucket",
                            similarity=similarity,
                        )
                        for dup, kept_item, reason, similarity in bucket_removed
                    ],
                )
            )

        groups, cross = self._global_groups(kept, hashes, shingle_sets, minhashes)
        for key, pairs in removed.items():
            for dup, kept_item, _reason, _sim in pairs:
                groups[dup.uid] = groups[kept_item.uid]
        return DedupResult(
            kept=kept, removed=removed, hashes=hashes, groups=groups, bucket_reports=reports, cross_groups=cross
        )

    def _global_groups(
        self,
        kept: dict[str, list[DedupItem]],
        hashes: dict[str, str],
        shingle_sets: dict[str, set[str]],
        minhashes: dict[str, MinHash],
    ) -> tuple[dict[str, str], list[CrossGroup]]:
        ordered: list[DedupItem] = [item for key in sorted(kept) for item in kept[key]]
        parent: dict[str, str] = {item.uid: item.uid for item in ordered}
        rank = {item.uid: i for i, item in enumerate(ordered)}

        def find(uid: str) -> str:
            while parent[uid] != uid:
                parent[uid] = parent[parent[uid]]
                uid = parent[uid]
            return uid

        def union(a: str, b: str) -> None:
            ra, rb = find(a), find(b)
            if ra == rb:
                return
            if rank[ra] <= rank[rb]:
                parent[rb] = ra
            else:
                parent[ra] = rb

        by_uid = {item.uid: item for item in ordered}
        lsh = self._new_lsh()
        by_hash: dict[str, str] = {}
        for item in ordered:
            digest = hashes[item.uid]
            if digest in by_hash:
                union(by_hash[digest], item.uid)
            else:
                by_hash[digest] = item.uid
            mh = minhashes[item.uid]
            for candidate in sorted(lsh.query(mh)):
                if same_block(item, by_uid[candidate]):
                    continue
                if jaccard(shingle_sets[item.uid], shingle_sets[candidate]) >= self.link_threshold:
                    union(candidate, item.uid)
            lsh.insert(item.uid, mh)

        groups: dict[str, str] = {}
        members: dict[str, list[DedupItem]] = {}
        for item in ordered:
            root = find(item.uid)
            groups[item.uid] = "grp_" + hashes[root][:12]
            members.setdefault(root, []).append(item)

        cross: list[CrossGroup] = []
        for root in sorted(members, key=lambda uid: rank[uid]):
            group_items = members[root]
            bucket_keys = sorted({it.bucket for it in group_items})
            if len(bucket_keys) > 1:
                cross.append(
                    CrossGroup(group=groups[root], members=[it.uid for it in group_items], buckets=bucket_keys)
                )
        return groups, cross
