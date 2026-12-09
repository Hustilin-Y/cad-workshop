"""Customer orders: `orders/<yyyy-mm-dd>-<slug>/` with a brief, the questions and the measure sheet.

`orders/` is gitignored: customer data never reaches the repository. A brief starts with a TOML
block between `+++` lines, which `cad.py order list` reads.
"""

from __future__ import annotations

import json
import re
import shutil
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

STATUSES = ("brief", "measuring", "modelling", "approval", "printing", "delivered", "cancelled")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
BRIEF = "brief.md"
COPIED = ("questions.md", "measure-sheet.md")  # copied as they are: each order keeps the version it was sent
SUBFOLDERS = ("photos", "files")
FENCE = "+++"


class OrderError(ValueError):
    """An order can't be created: a bad slug or an existing folder."""


@dataclass
class OrderRow:
    id: str
    status: str
    customer: str = ""
    deadline: str = ""
    parts: list[str] = field(default_factory=list)
    note: str = ""  # why the status is "?" or flagged


def front_matter(text: str) -> dict:
    """The TOML block between the first two `+++` lines; ValueError with a short reason otherwise."""
    lines = text.lstrip("﻿").splitlines()
    if not lines or lines[0].strip() != FENCE:
        raise ValueError(f"no front matter (the first line is not {FENCE})")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == FENCE)
    except StopIteration:
        raise ValueError(f"front matter not closed (no second {FENCE} line)") from None
    try:
        return tomllib.loads("\n".join(lines[1:end]))
    except tomllib.TOMLDecodeError as e:
        raise ValueError(f"front matter is not valid TOML: {e}") from None


def _toml_str(value: str) -> str:
    """`value` escaped for the inside of a TOML basic string (JSON's escapes are valid TOML ones)."""
    return json.dumps(value, ensure_ascii=False)[1:-1]


def create(orders_dir: Path, templates_dir: Path, slug: str, customer: str = "", today: date | None = None) -> Path:
    """Create `<orders_dir>/<date>-<slug>/` from `templates_dir` (templates/order); return the folder."""
    if not SLUG_RE.match(slug):
        raise OrderError(f"slug {slug!r}: lowercase Latin letters, digits and single hyphens only (e.g. hose-cap)")
    day = (today or date.today()).isoformat()
    order_id = f"{day}-{slug}"
    folder = orders_dir / order_id
    if folder.exists():
        raise OrderError(f"order {order_id} already exists")
    text = (templates_dir / BRIEF).read_text(encoding="utf-8")
    text = text.replace("{{id}}", order_id).replace("{{date}}", day).replace("{{customer}}", _toml_str(customer))
    folder.mkdir(parents=True)
    (folder / BRIEF).write_text(text, encoding="utf-8", newline="\n")  # as the copied templates
    for name in COPIED:
        shutil.copyfile(templates_dir / name, folder / name)
    for name in SUBFOLDERS:
        (folder / name).mkdir()
    return folder


def _text(value) -> str:
    return "" if value is None else str(value)


def read_row(folder: Path) -> OrderRow:
    """One order's line for the list; a missing or broken brief gives status "?" and the reason."""
    brief = folder / BRIEF
    if not brief.is_file():
        return OrderRow(folder.name, "?", note=f"no {BRIEF}")
    try:
        meta = front_matter(brief.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        return OrderRow(folder.name, "?", note=str(e).splitlines()[0])
    parts = meta.get("parts", [])
    row = OrderRow(
        id=folder.name,
        status=_text(meta.get("status", "")) or "?",
        customer=_text(meta.get("customer")),
        deadline=_text(meta.get("deadline")),
        parts=[_text(p) for p in parts] if isinstance(parts, list) else [_text(parts)],
    )
    if "status" not in meta:
        row.note = "no status"
    elif row.status not in STATUSES:
        row.note = f"unknown status (use one of: {', '.join(STATUSES)})"
    elif meta.get("id") not in (None, folder.name):
        row.note = f"id in {BRIEF} is {meta['id']!r}"
    licences = licence_notes(folder.parent.parent, row.parts)
    if licences:
        row.note = ". ".join(n for n in (row.note, *licences) if n)
    return row


def licence_notes(root: Path, parts: list[str]) -> list[str]:
    """A note per part that is a remix whose licence limits a paid print or names none (C8):
    a warning only, the order is not blocked."""
    from cadlib import licence

    out = []
    for part in parts:
        folder = root / part
        verdict = licence.for_folder(folder) if folder.is_dir() else None
        if verdict is not None and verdict.warns:
            out.append(f"{part}: licence {verdict.kind}")
    return out


def list_orders(orders_dir: Path) -> list[OrderRow]:
    """Every order folder's row, sorted by id (the folder name, which starts with the date)."""
    if not orders_dir.is_dir():
        return []
    folders = [d for d in orders_dir.iterdir() if d.is_dir() and not d.name.startswith(".")]
    return [read_row(d) for d in sorted(folders, key=lambda d: d.name)]


def format_table(rows: list[OrderRow]) -> list[str]:
    """The rows as an aligned text table; a flagged status gets a `!` and its note in the last column."""
    head = ["id", "status", "customer", "deadline", "parts"]
    cells = []
    for r in rows:
        status = f"{r.status} !" if r.note and r.status != "?" else r.status
        cells.append([r.id, status, r.customer or "-", r.deadline or "-", ", ".join(r.parts) or "-"])
    if any(r.note for r in rows):
        head.append("note")
        for line, r in zip(cells, rows):
            line.append(r.note)
    widths = [max(len(line[i]) for line in [head, *cells]) for i in range(len(head))]

    def fmt(line: list[str]) -> str:
        return "  ".join(c.ljust(w) for c, w in zip(line, widths)).rstrip()

    return [fmt(head), fmt(["-" * w for w in widths]), *(fmt(line) for line in cells)]
