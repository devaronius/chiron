#!/usr/bin/env python3
"""research — the researcher's verbs on an open `research` item (#48064).

Entry script for `aios.vault.research`.

Usage:
  python3 aiOS/tools/vault/research.py show --item <id>
  python3 aiOS/tools/vault/research.py publish --item <id> --review <id> --slug <slug> \
      --note docs/vault/calendar/research/<note>.md --title "<the question, short>" \
      [--description "<what you found>"]
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

from aios.ado.board.publish import publish_research  # noqa: E402
from aios.ado.client import AdoClient, BoardError  # noqa: E402
from aios.vault.research import ResearchError, main  # noqa: E402


def publish(**kwargs) -> None:
    """The board half of `publish`, joined here because a vault module may not import it."""
    try:
        publish_research(AdoClient(), **kwargs)
    except BoardError as exc:
        raise ResearchError(str(exc)) from None


if __name__ == "__main__":
    raise SystemExit(main(publish=publish))
