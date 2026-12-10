"""Customer orders: `orders/<yyyy-mm-dd>-<slug>/` with a brief, the questions and the measure sheet.

`orders/` is gitignored: customer data never reaches the repository. A brief starts with a TOML
block between `+++` lines, which `cad.py order list` reads.
"""

from __future__ import annotations

import hashlib
import json
import math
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
SHEET_RE = re.compile(r"^approval-(\d{4}-\d{2}-\d{2})(?:-(\d+))?\.png$")  # approval-2026-12-10(-2).png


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
    root = folder.parent.parent
    notes = [*licence_notes(root, row.parts), *approval_notes(root, row.status, meta)]
    if notes:
        row.note = ". ".join(n for n in (row.note, *notes) if n)
    return row


def approval_notes(root: Path, status: str, meta: dict) -> list[str]:
    """Warnings about the approval: printing before a yes, a model edited after it (a warning only)."""
    out = []
    if status in ("printing", "delivered") and not _text(meta.get("approved_on")):
        out.append("printing without approved_on")
    approved = meta.get("approved_models")
    if isinstance(approved, dict):
        current = model_hashes(root, [str(p) for p in approved])
        out += [f"{part}: model changed after approval" for part, h in approved.items() if current.get(part) != h]
    return out


ENTRY_FILES = ("model.py", "remix.py")   # as cad.py builds them


def entry_file(folder: Path) -> Path | None:
    """A part's model.py, or a remix's remix.py; None when the folder has neither."""
    return next((folder / name for name in ENTRY_FILES if (folder / name).is_file()), None)


def model_hashes(root: Path, parts: list[str]) -> dict[str, str]:
    """`{part: sha256}` of what builds each part: its model.py, or for a remix its remix.py and every
    file under source/ (a swapped original changes the part too). A part with neither is left out."""
    out = {}
    for part in parts:
        entry = entry_file(root / part)
        if entry is None:
            continue
        if entry.name == "model.py":
            out[part] = hashlib.sha256(entry.read_bytes()).hexdigest()
            continue
        h = hashlib.sha256(entry.read_bytes())
        source = entry.parent / "source"
        for f in sorted(source.rglob("*")) if source.is_dir() else ():
            if f.is_file():
                h.update(f.relative_to(source).as_posix().encode() + b"|")
                h.update(f.read_bytes())
        out[part] = h.hexdigest()
    return out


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


@dataclass
class Measure:
    size: str
    value_mm: float
    parameter: str = ""  # the model's UPPER_CASE parameter for this size, "" when none


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def measurements(text: str) -> list[Measure]:
    """The rows of the first table under `## Measurements` (a later table there is not read). The
    `Value, mm` and optional `Parameter` columns are found by header name. A row with no value (not
    measured yet) is skipped; ValueError names a row whose value is not a finite number or that has
    a value and no size."""
    lines = text.splitlines()
    try:
        start = next(i for i, ln in enumerate(lines) if ln.strip().lower() == "## measurements") + 1
    except StopIteration:
        return []
    table = []
    for ln in lines[start:]:
        if ln.startswith("## "):
            break
        if ln.strip().startswith("|"):
            table.append(_cells(ln))
        elif table:
            break  # the first table ended
    if not table:
        return []
    header = [c.lower() for c in table[0]]
    try:
        value_col = header.index("value, mm")
    except ValueError:
        raise ValueError("measurements table has no 'Value, mm' column") from None
    param_col = header.index("parameter") if "parameter" in header else None
    out = []
    number = 0
    for cells in table[1:]:
        if all(re.fullmatch(r":?-+:?", c) for c in cells if c) and any(cells):
            continue  # the |---|---| separator
        number += 1
        cells = cells + [""] * (len(header) - len(cells))
        size, raw = cells[0], cells[value_col]
        if not raw:
            continue
        if not size:
            raise ValueError(f"measurements row {number}: value {raw!r} has no size")
        try:
            value = float(raw.replace(",", "."))
        except ValueError:
            raise ValueError(f"measurement {size!r}: value {raw!r} is not a number") from None
        if not math.isfinite(value):
            raise ValueError(f"measurement {size!r}: value {raw!r} is not a finite number")
        out.append(Measure(size, value, cells[param_col] if param_col is not None else ""))
    return out


def _toml_value(value) -> str:
    if isinstance(value, str):
        return f'"{_toml_str(value)}"'
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"can't write {value} as TOML")
        return repr(value)
    if isinstance(value, dict):
        if not value:
            return "{}"
        return "{ " + ", ".join(f'"{_toml_str(k)}" = {_toml_value(v)}' for k, v in value.items()) + " }"
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    raise TypeError(f"can't write {type(value).__name__} as TOML")


def _comment_start(rest: str) -> int:
    """Index of a `#` outside quotes in the text after `key =`, or len(rest)."""
    quote = ""
    i = 0
    while i < len(rest):
        c = rest[i]
        if quote:
            if c == "\\" and quote == '"':
                i += 1
            elif c == quote:
                quote = ""
        elif c in "\"'":
            quote = c
        elif c == "#":
            return i
        i += 1
    return len(rest)


def set_front(text: str, key: str, value) -> str:
    """Set `key` in the front matter: replace its line (a trailing `# comment` stays) or add it before
    the closing `+++`. The rest of the file stays byte for byte."""
    lines = text.splitlines(keepends=True)
    start = 1 if lines and lines[0].lstrip("\ufeff").strip() == FENCE else None
    if start is None:
        raise ValueError(f"no front matter (the first line is not {FENCE})")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == FENCE)
    except StopIteration:
        raise ValueError(f"front matter not closed (no second {FENCE} line)") from None
    new = _toml_value(value)
    pattern = re.compile(rf"^(\s*{re.escape(key)}\s*=\s*)(.*?)(\r?\n?)$", re.DOTALL)
    for i in range(1, end):
        m = pattern.match(lines[i])
        if m:
            rest = m.group(2)
            cut = _comment_start(rest)
            tail = rest[cut:]
            pad = rest[len(rest[:cut].rstrip()):cut] if tail else ""
            lines[i] = f"{m.group(1)}{new}{pad}{tail}{m.group(3)}"
            return "".join(lines)
    eol = "\r\n" if lines[end].endswith("\r\n") else "\n"
    lines.insert(end, f"{key} = {new}{eol}")
    return "".join(lines)


def _eol(lines: list[str]) -> str:
    """The file's line ending: that of its last ended line (CRLF or LF), LF for a file without one."""
    ended = next((ln for ln in reversed(lines) if ln.endswith("\n")), "\n")
    return "\r\n" if ended.endswith("\r\n") else "\n"


def add_line(text: str, heading: str, line: str) -> str:
    """Append `- line` at the end of the section `## heading` (after its last non-blank line);
    a missing section is added at the end of the text. The new lines take the file's line ending."""
    lines = text.splitlines(keepends=True)
    eol = _eol(lines)
    head = f"## {heading}".lower()
    try:
        start = next(i for i, ln in enumerate(lines) if ln.strip().lower() == head)
    except StopIteration:
        sep = "" if not text or text.endswith(eol * 2) else (eol if text.endswith("\n") else eol * 2)
        return f"{text}{sep}## {heading}{eol}{eol}- {line}{eol}"
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    last = start
    for i in range(start + 1, end):
        if lines[i].strip():
            last = i
    if not lines[last].endswith("\n"):
        lines[last] += eol
    lines.insert(last + 1, f"- {line}{eol}")
    return "".join(lines)


def whole_over_zero(value) -> int | None:
    """`value` as an int when it is a whole number over 0 (an int, or a float such as 2.0), else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not (math.isfinite(value) and value.is_integer()):
        return None
    return int(value) if value > 0 else None


def _sheet_key(path: Path) -> tuple[date, int] | None:
    m = SHEET_RE.match(path.name)
    if not m:
        return None
    try:
        day = date.fromisoformat(m.group(1))
    except ValueError:
        return None
    return day, int(m.group(2) or 1)


def newest_sheet(folder: Path) -> Path | None:
    """The newest `approval-<yyyy-mm-dd>(-N).png` in `folder` by date, then number; other names
    (approval-final.png) are not sheets."""
    sheets = [(key, p) for p in folder.glob("approval-*.png") if (key := _sheet_key(p))]
    return max(sheets)[1] if sheets else None


def next_sheet(folder: Path, day: date) -> Path:
    """A new sheet's path for `day`: approval-<day>.png, then -2, -3, ... past the highest number of
    that day (its PNG or its sidecar), so a sheet already sent is never overwritten."""
    taken = [key[1] for p in folder.glob(f"approval-{day.isoformat()}*")
             if (key := _sheet_key(p.with_suffix(".png"))) and key[0] == day]
    n = max(taken, default=0) + 1
    while True:
        name = f"approval-{day.isoformat()}" + (f"-{n}" if n > 1 else "") + ".png"
        if not (folder / name).exists() and not (folder / name).with_suffix(".json").exists():
            return folder / name
        n += 1


def sidecar(png: Path) -> Path:
    """The sheet's record beside it: approval-<...>.json with the model hashes and the PNG's hash."""
    return png.with_suffix(".json")
