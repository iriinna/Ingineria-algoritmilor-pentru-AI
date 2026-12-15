"""Run the Phase 3 scripts in order. Those that need labels are skipped until data/annotated.jsonl exists.

Usage: python -m analysis.run_all
"""

from __future__ import annotations

import subprocess
import sys

from analysis.common import parse
from pipeline.common import ANNOTATED, REPO

NEED_LABELS = ("topics", "difficulty", "mock_vs_admission")
ORDER = ("stats", "topics", "difficulty", "overlap", "mock_vs_admission", "answer_letters")


def main() -> None:
    parse(__doc__)
    for name in ORDER:
        if name in NEED_LABELS and not ANNOTATED.exists():
            print(f"analysis.{name}: skipped, it needs data/annotated.jsonl")
            continue
        print(f"analysis.{name}", flush=True)
        subprocess.run([sys.executable, "-m", f"analysis.{name}"], cwd=REPO, check=True, stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    main()
