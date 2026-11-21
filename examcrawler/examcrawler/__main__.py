"""Entry point for ``python -m examcrawler``."""

from __future__ import annotations

from examcrawler.cli import app


def main() -> None:
    app()


if __name__ == "__main__":
    main()
