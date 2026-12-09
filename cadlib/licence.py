"""A remix's licence from its SOURCE.md, read for a warning only (order readiness C8).

The workshop sells a printing service, and the owner decides about each model: nothing here blocks
a build, a quote or an order. A build of a remix reports a `Licence` line, and `order list` flags an
order whose parts include a remix whose licence limits commercial use or remixing, or names none.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

LINE_RE = re.compile(r"^[ \t]*-[ \t]*Licen[cs]e:[ \t]*(.*)$", re.IGNORECASE | re.MULTILINE)  # [ \t]: an empty licence must not take the next line

# Checked in this order: the first match decides. Lower case, matched as words.
NON_COMMERCIAL = ("nc", "non-commercial", "noncommercial", "non commercial", "personal use", "personal only",
                  "standard digital file", "all rights reserved")
NO_DERIVATIVES = ("nd", "no derivatives", "noderivatives", "no derivs")
OPEN = ("cc0", "public domain", "cc by", "cc-by", "cc by-sa", "mit", "gpl", "lgpl", "bsd", "apache",
        "commercial use allowed", "free for commercial use")


@dataclass(frozen=True)
class Assessment:
    kind: str       # "open", "non-commercial", "no-derivatives", "unknown", "missing"
    licence: str    # as written in SOURCE.md, "" when missing
    message: str

    @property
    def warns(self) -> bool:
        return self.kind != "open"


def read(source_md: Path) -> str | None:
    """The text after "- Licence:" in SOURCE.md ("" when empty), or None without the file or the line."""
    if not source_md.is_file():
        return None
    match = LINE_RE.search(source_md.read_text(encoding="utf-8"))
    return match.group(1).strip() if match else None


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any(re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", text) for w in words)


def assess(licence: str | None) -> Assessment:
    """What the licence says about a paid print of a remix, as a short message."""
    text = (licence or "").strip()
    low = text.lower()
    if not text:
        return Assessment("missing", "", "no licence in SOURCE.md: fill it in from the model's page")
    if _has(low, NON_COMMERCIAL):
        return Assessment("non-commercial", text, f"{text}: the author allows no commercial use, "
                          "a paid print may need their permission")
    if _has(low, NO_DERIVATIVES):
        return Assessment("no-derivatives", text, f"{text}: the author allows no changed copies, "
                          "a remix may need their permission")
    if _has(low, OPEN):
        return Assessment("open", text, f"{text}: commercial use and changes allowed, keep the attribution")
    return Assessment("unknown", text, f"{text}: not a licence this check knows, read its terms")


def for_folder(folder: Path) -> Assessment | None:
    """The assessment of a remix folder (one with SOURCE.md), or None for an own part."""
    source_md = folder / "SOURCE.md"
    if not source_md.is_file():
        return None
    return assess(read(source_md))
