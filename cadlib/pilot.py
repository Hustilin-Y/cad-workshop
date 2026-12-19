"""Pilot metrics: per delivered order the days, the owner's hours, the Claude Code tokens and the
prints until the part fitted (`cad.py order pilot`).

Tokens come from the Claude Code session logs on this PC (`~/.claude/projects/<project>/<session>.jsonl`,
sub-agents in `<project>/<session>/subagents/*.jsonl`). A transcript belongs to an order when any of
its lines names the order's folder `orders/<id>`; a sub-agent's transcript also belongs to the orders
of its parent session. Assistant entries repeat per content block with the same `message.id`, and a
resumed session repeats earlier messages, so each message is counted once per order.

Only the order's part of a session counts: its messages from the first line that names the order (a
sub-agent's from the time its parent first named it) to the end of the day the order was delivered,
in local time. One long session may work on other things before and after: those are not the order's.
A message without a timestamp counts once the order is named.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

USAGE_KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
TOKEN_HEADS = ("in", "out", "cache read", "cache write")


def default_logs() -> Path:
    return Path.home() / ".claude" / "projects"


def order_pattern(ids: list[str]) -> re.Pattern:
    """`orders/<id>` with `/` or `\\` (escaped in JSON as `\\\\`), the id not followed by a letter,
    digit, `_` or `-`: `orders/2026-12-01-cap` does not match inside `orders/2026-12-01-cap-ring`."""
    alt = "|".join(re.escape(i) for i in sorted(set(ids), key=len, reverse=True))
    return re.compile(rf"orders[/\\]+({alt})(?![\w-])")


@dataclass
class Transcript:
    mentions: set[str] = field(default_factory=set)
    usage: dict[str, list[int]] = field(default_factory=dict)  # message id -> the four counts
    first: dict[str, tuple[int, datetime | None]] = field(default_factory=dict)  # order -> (line, time) first named
    at: dict[str, tuple[int, datetime | None]] = field(default_factory=dict)     # message id -> (line, time) first seen


def _time(value) -> datetime | None:
    """An entry's ISO timestamp (`2026-12-10T17:03:00.123Z`) as an aware datetime, None when absent or bad."""
    if not isinstance(value, str) or not value:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo is not None else None


def _count(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def read_transcript(path: Path, pattern: re.Pattern) -> Transcript:
    """The orders a JSONL transcript names and its assistant messages' usage. Lines that are not JSON
    objects (a line cut off by a crash, a broken file) and unreadable files are skipped quietly."""
    out = Transcript()
    try:
        f = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return out
    with f:
        try:
            for n, line in enumerate(f):
                found = {m.group(1) for m in pattern.finditer(line)}
                if not found and '"usage"' not in line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(entry, dict):
                    continue
                when = _time(entry.get("timestamp"))
                out.mentions |= found
                for oid in found:
                    out.first.setdefault(oid, (n, when))
                message = entry.get("message")
                if entry.get("type") != "assistant" or not isinstance(message, dict):
                    continue
                usage = message.get("usage")
                if not isinstance(usage, dict):
                    continue
                key = message.get("id") or entry.get("requestId") or entry.get("uuid") or f"{path}:{n}"
                counts = [_count(usage.get(k)) for k in USAGE_KEYS]
                seen = out.usage.get(str(key))
                # the blocks of one message carry its usage each; the last may hold the final output count
                out.usage[str(key)] = counts if seen is None else [max(a, b) for a, b in zip(seen, counts)]
                out.at.setdefault(str(key), (n, when))
        except OSError:
            pass
    return out


@dataclass
class Scan:
    tokens: dict[str, list[int]] = field(default_factory=dict)     # order -> in, out, cache read, cache write
    shared: list[tuple[str, list[str]]] = field(default_factory=list)  # (transcript, its orders) for 2+ orders


def scan(logs: Path, ids: list[str], until: dict[str, date | None] | None = None) -> Scan:
    """Sum the tokens of every transcript under `logs` per order in `ids`: each order's part of each
    transcript (module docstring), up to the end of its day in `until` (its delivery) when given."""
    until = until or {}
    result = Scan()
    if not ids or not logs.is_dir():
        return result
    pattern = order_pattern(ids)
    per_order: dict[str, dict[str, list[int]]] = {}
    parents: dict[Path, Transcript] = {}

    def belongs(t: Transcript, key: str, oid: str, start: tuple[int | None, datetime | None]) -> bool:
        line, when = t.at.get(key, (0, None))
        first_line, first_time = start
        if first_line is not None and line < first_line:
            return False   # before the order was named in this transcript
        if first_line is None and first_time is not None and when is not None and when < first_time:
            return False   # a sub-agent's message from before its parent named the order
        last = until.get(oid)
        return last is None or when is None or when.astimezone().date() <= last

    def take(t: Transcript, owners: set[str], label: str, parent: Transcript | None = None) -> None:
        for oid in owners:
            merged = per_order.setdefault(oid, {})
            if oid in t.first:
                start = (t.first[oid][0], None)
            else:
                start = (None, parent.first[oid][1] if parent is not None and oid in parent.first else None)
            for key, counts in t.usage.items():
                if not belongs(t, key, oid, start):
                    continue
                seen = merged.get(key)
                merged[key] = counts if seen is None else [max(a, b) for a, b in zip(seen, counts)]
        if len(owners) > 1:
            result.shared.append((label, sorted(owners)))

    for path in sorted(logs.glob("*/*.jsonl")):
        t = read_transcript(path, pattern)
        parents[path] = t
        take(t, t.mentions, f"{path.parent.name}/{path.stem}")
    for path in sorted(logs.glob("*/*/subagents/*.jsonl")):
        session = path.parent.parent
        parent = session.parent / f"{session.name}.jsonl"
        t = read_transcript(path, pattern)
        parent_t = parents.get(parent)
        inherited = parent_t.mentions if parent_t is not None else set()
        owners = t.mentions | inherited
        # a sub-agent of a session already noted as shared is not noted again
        label = f"{session.parent.name}/{session.name} sub-agent {path.stem}"
        take(t, owners, label if owners != inherited else "", parent_t)
    result.shared = [(label, owners) for label, owners in result.shared if label]
    result.tokens = {oid: [sum(c[i] for c in msgs.values()) for i in range(len(USAGE_KEYS))]
                     for oid, msgs in per_order.items()}
    return result


@dataclass
class PilotRow:
    id: str
    days: int | None = None
    hours: float | None = None
    tokens: list[int] | None = None
    fit: int | None = None          # the 1-based place of fit_print in prints
    verdict: str = ""


def _day(value) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value:
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None


def pilot_row(order_id: str, meta: dict) -> PilotRow:
    """A delivered order's row from its brief; a missing or empty key (a brief from before the pilot
    keys) leaves its cell unknown."""
    created, delivered = _day(meta.get("created")), _day(meta.get("delivered_on"))
    hours = meta.get("owner_hours")
    ok_hours = isinstance(hours, (int, float)) and not isinstance(hours, bool) and math.isfinite(hours) and hours > 0
    prints = meta.get("prints")
    fit_print = meta.get("fit_print")
    fit = None
    if isinstance(prints, list) and fit_print not in (None, "", 0):
        fit = next((i + 1 for i, p in enumerate(prints) if str(p) == str(fit_print)), None)
    verdict = meta.get("verdict")
    return PilotRow(
        id=order_id,
        days=(delivered - created).days if created and delivered else None,
        hours=float(hours) if ok_hours else None,
        fit=fit,
        verdict=" ".join(verdict.split()) if isinstance(verdict, str) else "",
    )


def format_rows(rows: list[PilotRow]) -> list[str]:
    """An aligned table: numbers to the right, the verdict last and in full."""
    head = ["id", "days", "hours", *TOKEN_HEADS, "prints to fit", "verdict"]
    cells = []
    for r in rows:
        tokens = [f"{n:,}" for n in r.tokens] if r.tokens is not None else ["-"] * len(TOKEN_HEADS)
        cells.append([r.id, "-" if r.days is None else str(r.days), "-" if r.hours is None else f"{r.hours:g}",
                      *tokens, "-" if r.fit is None else str(r.fit), r.verdict or "-"])
    widths = [max(len(line[i]) for line in [head, *cells]) for i in range(len(head))]
    last = len(head) - 1

    def fmt(line: list[str]) -> str:
        return "  ".join(c if i == last else (c.ljust(w) if i == 0 else c.rjust(w))
                         for i, (c, w) in enumerate(zip(line, widths))).rstrip()

    return [fmt(head), fmt(["-" * w for w in widths]), *(fmt(line) for line in cells)]
