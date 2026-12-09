"""Personalised items: one model, a list of texts, one 3MF (cad.py names).

The list is a `.txt` file (one value per line), a `.csv` file (a header row of parameter names, a
row per copy) or values separated by commas on the command line. Every value goes into the model
as text. `cad.py names` builds each copy as a kit part and lays them out on as few plates as fit.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path


def read_list(arg: str, param: str | None, cwd: Path) -> list[dict[str, str]]:
    """The copies to build, each a {parameter: text} dict. `param` names the parameter of a `.txt`
    or comma list (a `.csv` names its own in its header). ValueError says what is wrong."""
    path = Path(arg)
    if not path.is_absolute():
        path = cwd / path
    suffix = path.suffix.lower()
    if suffix in (".txt", ".csv") or path.is_file():
        if not path.is_file():
            raise ValueError(f"no list file {arg}")
        try:
            text = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError(f"{arg} is not UTF-8: save it as UTF-8 (Excel: \"CSV UTF-8\", Notepad: UTF-8)") from None
        rows = _csv(text) if suffix == ".csv" else [{param or "": v} for v in _lines(text)]
    else:
        rows = [{param or "": v.strip()} for v in arg.split(",") if v.strip()]
    if not rows:
        raise ValueError(f"the list {arg} has no values")
    if suffix != ".csv" and not param:
        raise ValueError("which parameter takes the text: give --param NAME or set TEXT_PARAM in the model")
    return rows


def _lines(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        value = line.strip()
        if value and not value.startswith("#"):
            out.append(value)
    return out


def _csv(text: str) -> list[dict[str, str]]:
    first = next((line for line in text.splitlines() if line.strip()), "")
    delimiter = ";" if ";" in first and "," not in first else ","   # Excel in a Ukrainian or Russian locale
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [r for r in reader if any(c.strip() for c in r)]
    if not rows:
        return []
    header = [h.strip() for h in rows[0]]
    if not all(header) or len(set(header)) != len(header):
        raise ValueError("the CSV's first row must name each parameter once (NAME,YEAR)")
    out = []
    for n, row in enumerate(rows[1:], 2):
        if len(row) != len(header):
            raise ValueError(f"CSV row {n} has {len(row)} values, the header {len(header)}")
        out.append({h: c.strip() for h, c in zip(header, row)})
    return out


def missing_glyphs(text: str, font: str | None = None) -> list[str]:
    """The characters of `text` the lettering font (`font`: one in fonts/, None: the default) lacks;
    ValueError when there is no such font."""
    from cadlib.text import find_font, missing_glyphs as missing

    return missing(text, find_font(font).path if font else None)


def object_names(rows: list[dict[str, str]]) -> list[str]:
    """A name per copy for the 3MF: its values but the FONT joined by spaces; a repeated name gets #2, #3."""
    bases = [" ".join(v for k, v in row.items() if v and k != "FONT") or "copy" for row in rows]
    taken = set(bases)   # a suffixed name never takes one the list itself has ("Аня", "Аня", "Аня#2")
    seen: dict[str, int] = {}
    out = []
    for base in bases:
        seen[base] = seen.get(base, 0) + 1
        name = base
        if seen[base] > 1:
            n = seen[base]
            while f"{base}#{n}" in taken:
                n += 1
            seen[base] = n
            name = f"{base}#{n}"
            taken.add(name)
        out.append(name)
    return out
