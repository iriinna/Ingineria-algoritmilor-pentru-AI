"""raw_pdfs.zip, to be published as a release asset: the PDFs behind the corpus with their answer
sheets and solutions, and the download log with their sources. Unzipped in data/raw/ it makes the
links of the annotation files work; README.md says how to rebuild from it.

Usage: python -m pipeline.package
"""

from __future__ import annotations

import argparse
import zipfile

from pipeline.common import CORPUS, CRAWLER, DUP_MEMBERS, RAW, ROOT, read_jsonl

MANIFEST = CRAWLER / "reports" / "download_manifest.jsonl"


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    files = sorted({r["doc_file"] for path in (CORPUS, DUP_MEMBERS) for r in read_jsonl(path)})
    everything = [p for p in RAW.rglob("*.pdf") if "physics" not in p.relative_to(RAW).parts]
    missing = [f for f in files if not (RAW / f).exists()]
    if missing:
        raise SystemExit(f"{len(missing)} PDFs are missing in {RAW}, for example {missing[0]}")
    target = ROOT / "raw_pdfs.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(everything):
            archive.write(path, path.relative_to(RAW).as_posix())
        archive.write(MANIFEST, MANIFEST.name)
    print(f"{target}: {len(everything)} PDFs, {target.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
