"""Packages of a folder, for the ``path`` command."""

from pathlib import Path

from . import package


def cards_in(folder):
    return [package.read(p) for p in sorted(Path(folder).glob("*.kbcard"))]
