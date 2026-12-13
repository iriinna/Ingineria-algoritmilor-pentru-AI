"""P1.2 and P1.5: the 100-item extraction audit.

Usage:
  python -m pipeline.audit prepare        # annotation/audit_100.xlsx
  python -m pipeline.audit report         # after it is filled: reports/audit_100.md
"""

from __future__ import annotations

import argparse
from collections import Counter

from pipeline.common import ANNOTATION, CORPUS, REPORTS, fmt_rate, md_table, rate, read_jsonl, stratified_sample, update_numbers, write_text
from pipeline.sheets import Column, pdf_link, read_sheet, write_sheet

PATH = ANNOTATION / "audit_100.xlsx"
CHECKS = {
    "split_error": "two exercises merged in one, or one exercise cut",
    "ocr_error": "wrong symbols or diacritics that change the meaning",
    "formula_broken": "a formula cannot be read as plain text",
    "figure_missing": "the statement refers to a figure that is not there",
    "wrong_subject": "the subject (math or informatics) is wrong",
}


def prepare(force: bool) -> None:
    # Some items were typed by hand: there is no extraction to audit.
    items = stratified_sample([c for c in read_jsonl(CORPUS) if c["extraction"] != "manual"], 100, minimum=10)
    columns = [
        Column("id", 24, values=[i["id"] for i in items]),
        Column("university", 11, values=[i["university"] for i in items]),
        Column("subject", 12, values=[i["subject"] for i in items]),
        Column("doc_file", 30, values=[i["doc_file"] for i in items]),
        Column("page", 7, values=[i["page"] for i in items]),
        Column("pdf", 7, values=[pdf_link(i) for i in items]),
        Column("text", 90, values=[i["text"] for i in items]),
        *(Column(name, 12, fill=True, choices=[0, 1]) for name in CHECKS),
        Column("comment", 40, fill=True, optional=True),
    ]
    notes = [
        "Extraction audit, 100 items. Compare the text with the PDF page (the link works after raw_pdfs.zip is unzipped in data/raw/).",
        "Fill every yellow column with 0 (no problem) or 1 (problem). The comment is optional.",
        *(f"{name}: {meaning}" for name, meaning in CHECKS.items()),
        "Then run: python -m pipeline.audit report",
    ]
    write_sheet(PATH, columns, notes, force)
    print(f"{PATH}: {dict(Counter(i['university'] for i in items))}")


def report() -> None:
    rows = read_sheet(PATH, dict.fromkeys(CHECKS, (0, 1)))
    n = len(rows)
    rates = {name: rate(sum(r[name] for r in rows), n) for name in CHECKS}
    rates["any_error"] = rate(sum(any(r[name] for name in CHECKS) for r in rows), n)
    sizes = Counter(r["university"] for r in rows)
    per_university = [
        (u, sizes[u], *(sum(r[name] for r in rows if r["university"] == u) for name in CHECKS)) for u in sorted(sizes)
    ]
    corpus = {c["id"]: c for c in read_jsonl(CORPUS)}
    groups = {"UPB": [r for r in rows if r["university"] == "UPB"], "read by OCR": [r for r in rows if corpus[r["id"]]["extraction"] == "ocr"]}
    apart = {g: {name: rate(sum(r[name] for r in part), len(part)) for name in CHECKS} for g, part in groups.items()}
    comments = [(r["id"], r["comment"]) for r in rows if r.get("comment")]
    write_text(
        REPORTS / "audit_100.md",
        f"# Extraction audit\n\nAutomatic check with a language model, against the PDF pages. "
        "A formula counts as broken when its structure or an exponent that matters is lost, or when an operator became a letter "
        "(the integral sign read as Z); an exponent lost only in a bound (10^5 read as 105) is not counted. "
        "An exercise without the statement it shares with its neighbours counts as a split error.\n\n"
        f"{n} crawled items, stratified by university with at least 10 each, seed 42. "
        "Rates with 95% Wilson intervals; small universities are over-represented, so the rates describe this sample, "
        "not the corpus exactly.\n\n"
        + md_table(["Problem", "Rate"], [(k, fmt_rate(v)) for k, v in rates.items()])
        + "\n\n## UPB and the exercises read by OCR\n\n"
        + md_table(["Problem", *(f"{g} (n={len(groups[g])})" for g in groups)], [(name, *(fmt_rate(apart[g][name]) for g in groups)) for name in CHECKS])
        + "\n\n## Problems per university\n\n"
        + md_table(["University", "Items", *CHECKS], per_university)
        + ("\n\n## Comments\n\n" + md_table(["Item", "Comment"], comments) if comments else ""),
    )
    update_numbers(**{f"audit_{k}": v for k, v in rates.items()}, audit_upb=apart["UPB"], audit_ocr=apart["read by OCR"], audit_checked_by="language model")
    print((REPORTS / "audit_100.md").read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=["prepare", "report"])
    parser.add_argument("--force", action="store_true", help="write the xlsx again, losing what was filled in")
    args = parser.parse_args()
    prepare(args.force) if args.step == "prepare" else report()


if __name__ == "__main__":
    main()
