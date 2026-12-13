"""P1.1 and P1.4 (gate before P3.2): is 0.85 the right threshold for removing duplicates?

Usage:
  python -m pipeline.dup_check prepare    # annotation/dup_pairs_50.xlsx
  python -m pipeline.dup_check report     # after it is filled: reports/dup_threshold.md and the decision
"""

from __future__ import annotations

import argparse
import random

from pipeline.common import ANNOTATION, CORPUS, DUP_MEMBERS, REPORTS, SEED, fmt_rate, md_table, rate, read_jsonl, shingle_set, similar_pairs, update_numbers, write_text
from pipeline.sheets import Column, read_sheet, write_sheet

PATH = ANNOTATION / "dup_pairs_50.xlsx"
VERDICTS = ["same", "parameter_variant", "different"]
PER_GROUP = 25
MAX_WRONG = 2  # more wrong removals than this among the 25 raise the threshold


def prepare(force: bool) -> None:
    corpus = {c["id"]: c for c in read_jsonl(CORPUS)}
    removed = [
        (corpus[d["kept_id"]], d, d["similarity_to_kept"])
        for d in read_jsonl(DUP_MEMBERS)
        if 0.85 <= d["similarity_to_kept"] < 0.95 and corpus[d["kept_id"]]["extraction"] != "manual"
    ]
    kept = []
    for subject in ("math", "informatics"):
        items = [c for c in corpus.values() if c["subject"] == subject and c["extraction"] != "manual"]
        sets = [shingle_set(i["text"]) for i in items]
        kept += [(items[i], items[j], s) for i, j, s in similar_pairs(sets, sets, 0.75) if i < j and s < 0.85]
    rng = random.Random(SEED)
    print(f"removed pairs in [0.85, 0.95): {len(removed)}; kept pairs in [0.75, 0.85): {len(kept)}")
    pairs = [("removed", *p) for p in rng.sample(removed, min(PER_GROUP, len(removed)))]
    pairs += [("kept", *p) for p in rng.sample(kept, min(PER_GROUP, len(kept)))]
    rng.shuffle(pairs)
    columns = [
        Column("pair", 6, values=list(range(1, len(pairs) + 1))),
        Column("id_a", 22, values=[p[1]["id"] for p in pairs]),
        Column("id_b", 22, values=[p[2]["id"] for p in pairs]),
        Column("text_a", 70, values=[p[1]["text"] for p in pairs]),
        Column("text_b", 70, values=[p[2]["text"] for p in pairs]),
        Column("similarity", 11, values=[round(p[3], 3) for p in pairs]),
        Column("group", 10, values=[p[0] for p in pairs]),
        Column("verdict", 20, fill=True, choices=VERDICTS),
    ]
    notes = [
        "Duplicate check, 50 pairs. Read both texts and choose the verdict from the list.",
        "same: the same exercise (layout, option order or extraction noise may differ)",
        "parameter_variant: the same exercise with other numbers, functions or data",
        "different: different exercises",
        "Then run: python -m pipeline.dup_check report",
    ]
    write_sheet(PATH, columns, notes, force)
    print(PATH)


def report() -> None:
    rows = read_sheet(PATH, {"verdict": VERDICTS})
    removed = [r for r in rows if r["group"] == "removed"]
    kept = [r for r in rows if r["group"] == "kept"]
    wrong = sum(r["verdict"] != "same" for r in removed)
    false_merge = rate(wrong, len(removed))
    miss = rate(sum(r["verdict"] == "same" for r in kept), len(kept))
    threshold = 0.95 if wrong > MAX_WRONG else 0.85
    if threshold == 0.95:
        decision = (
            "More than 2 wrong removals: **the removal threshold goes up to 0.95**. Set `dedupe.near_dup_threshold: 0.95` in "
            "`examcrawler/config/settings.yaml` (pairs between 0.85 and 0.95 stay linked through `link_threshold`), then run "
            "`python -m examcrawler build-dataset` in `examcrawler/`, `python -m pipeline.build` and `python -m analysis.stats`."
        )
    else:
        decision = "At most 2 wrong removals: **the removal threshold stays 0.85**."
    counts = [(g, v, sum(r["verdict"] == v for r in rs)) for g, rs in (("removed", removed), ("kept", kept)) for v in VERDICTS]
    write_text(
        REPORTS / "dup_threshold.md",
        "# Duplicate threshold\n\nAn automatic check with a language model compared 25 removed pairs with similarity in [0.85, 0.95) and 25 kept pairs in "
        "[0.75, 0.85), seed 42. Intervals are 95% Wilson.\n\n"
        + md_table(
            ["Measure", "Rate"],
            [("False merges (removed, but not the same exercise)", fmt_rate(false_merge)), ("Misses (kept, but the same exercise)", fmt_rate(miss))],
        )
        + f"\n\n{decision}\n\n"
        + md_table(["Pairs", "Verdict", "Count"], counts),
    )
    update_numbers(dup_threshold=threshold, dup_false_merge_rate=false_merge, dup_miss_rate=miss, dup_checked_by="language model")
    print((REPORTS / "dup_threshold.md").read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=["prepare", "report"])
    parser.add_argument("--force", action="store_true", help="write the xlsx again, losing what was filled in")
    args = parser.parse_args()
    prepare(args.force) if args.step == "prepare" else report()


if __name__ == "__main__":
    main()
