"""RO-Admitere pipeline: from the crawler output to the published dataset."""

import sys
from pathlib import Path

# The repository folder examcrawler/ (the project) would shadow the package examcrawler/examcrawler/
# when a step runs from the repository root, so the project folder goes first on the path.
_PROJECT = str(Path(__file__).resolve().parents[1] / "examcrawler")
if _PROJECT not in sys.path:
    sys.path.insert(0, _PROJECT)
