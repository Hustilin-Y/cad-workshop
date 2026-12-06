"""Style log: cosmetics the style tools dropped or shrunk, collected while a model builds.

Tools call note(); the build report drains the notes after the model has been built.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator, Literal

Level = Literal["info", "warn"]


@dataclass(frozen=True)
class StyleNote:
    tool: str
    level: Level
    message: str


_notes: list[StyleNote] = []


def note(tool: str, message: str, level: Level = "warn") -> None:
    _notes.append(StyleNote(tool, level, message))


def drain() -> list[StyleNote]:
    """Returns the notes logged so far and clears the log."""
    notes = list(_notes)
    _notes.clear()
    return notes


@contextmanager
def captured() -> Iterator[list[StyleNote]]:
    """Notes logged inside the block go into the yielded list instead of the log (a caller that
    reports them in its own words)."""
    start = len(_notes)
    got: list[StyleNote] = []
    try:
        yield got
    finally:
        got.extend(_notes[start:])
        del _notes[start:]
