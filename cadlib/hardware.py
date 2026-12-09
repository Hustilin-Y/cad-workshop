"""Bought parts a part takes (roadmap C7): its `HARDWARE` declaration, checked against cadlib's size
tables, priced from `hardware.toml` (approximate prices typed in by the owner, never fetched).

    HARDWARE = [("screw M3x12", 4), ("insert M3", 4), ("magnet 6x2", 2)]

Counts are per copy of the part. `HARDWARE = []` says the part takes none.
"""

from __future__ import annotations

import math
import re
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from .fasteners import METRIC
from .magnets import magnet

ROOT = Path(__file__).resolve().parent.parent
PRICES_TOML = ROOT / "hardware.toml"
KINDS = ("screw", "nut", "washer", "insert", "magnet", "other")
# The helpers whose role marks mean the part cuts holes for bought parts (cadlib.roles sources).
HELPER_SOURCES = ("fasteners.", "magnets.")

_SCREW = re.compile(r"^(M\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)$", re.IGNORECASE)


@dataclass(frozen=True)
class Item:
    kind: str
    size: str        # "M3x12", "M3", "6x2", or the free text of `other`
    text: str        # as written in the model

    @property
    def key(self) -> str:
        """The price key in hardware.toml: "screw M3x12", "nut M3", "magnet 6x2", "other <text>"."""
        return f"{self.kind} {self.size}"

    @property
    def fallback(self) -> str | None:
        """A screw's price for any length ("screw M3"), used when its exact length has none."""
        return f"screw {self.size.split('x')[0]}" if self.kind == "screw" else None


def _metric(size: str, text: str) -> str:
    key = next((k for k in METRIC if k.lower() == size.lower()), None)
    if key is None:
        raise ValueError(f"{text!r}: {size} is not in cadlib.fasteners (there are {', '.join(METRIC)})")
    return key


def parse(text: object) -> Item:
    """One item as written ("screw M3x12 DIN912", "insert M3", "magnet 6x2", "other 608 bearing").
    A kit's FASTENERS name may leave out the kind for a screw ("M3x10 countersunk")."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"hardware item {text!r}: a text like \"screw M3x12\"")
    words = text.split()
    if words[0].lower() not in KINDS and len(words) > 1 and words[1].lower() in KINDS:
        words = [words[1], words[0], *words[2:]]   # "M3 nut" as well as "nut M3"
    kind = words[0].lower()
    if kind not in KINDS:
        if _SCREW.match(words[0]):
            kind, words = "screw", ["screw", *words]
        else:
            raise ValueError(f"hardware item {text!r}: start with one of {', '.join(KINDS)}")
    if kind == "other":
        rest = " ".join(words[1:])
        if not rest:
            raise ValueError(f"hardware item {text!r}: say what it is after \"other\"")
        return Item(kind, rest, text)
    if len(words) < 2:
        raise ValueError(f"hardware item {text!r}: the size is missing (e.g. \"{kind} M3\")")
    size = words[1]
    if kind == "screw":
        m = _SCREW.match(size)
        if not m:
            raise ValueError(f"{text!r}: a screw is M<d>x<length>, e.g. screw M3x12")
        size = f"{_metric(m.group(1), text)}x{float(m.group(2)):g}"
    elif kind == "magnet":
        try:
            size = magnet(size).name
        except ValueError as e:
            raise ValueError(f"{text!r}: {e}") from e
    else:
        size = _metric(size, text)
        if kind == "insert" and METRIC[size].insert_d is None:
            raise ValueError(f"{text!r}: cadlib.fasteners describes no heat-set insert for {size}")
    return Item(kind, size, text)


def declared(value: object, where: str = "") -> list[tuple[Item, int]] | None:
    """A model's HARDWARE checked: None when it has none, [] when it says it takes none."""
    if value is None:
        return None
    shape = f"{where}HARDWARE is a list of (item, count), e.g. [(\"screw M3x12\", 4)]"
    if not isinstance(value, (list, tuple)):
        raise ValueError(shape)
    out = []
    for entry in value:
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            raise ValueError(shape)
        text, count = entry
        if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
            raise ValueError(f"{where}HARDWARE {text!r}: the count is a whole number over 0, got {count!r}")
        try:
            out.append((parse(text), count))
        except ValueError as e:
            raise ValueError(f"{where}{e}") from e
    return out


def from_mapping(items: Mapping[str, int]) -> tuple[list[tuple[Item, int]], list[str]]:
    """A kit's FASTENERS {name: count}: the items that parse, and the names that do not (unpriced)."""
    out, unknown = [], []
    for text, count in items.items():
        try:
            out.append((parse(text), count))
        except ValueError:
            unknown.append(text)
    return out, unknown


def load_prices(path: Path = PRICES_TOML) -> dict[str, float]:
    """hardware.toml as {price key: UAH per piece}. ValueError for a bad entry."""
    if not path.is_file():
        return {}
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    out = {}
    for key, entry in data.items():
        if not isinstance(entry, dict):
            raise ValueError(f"hardware.toml: [{key!r}] needs pack_uah and pack_count")
        pack, count = entry.get("pack_uah"), entry.get("pack_count")
        ok_pack = isinstance(pack, (int, float)) and not isinstance(pack, bool) and math.isfinite(pack) and pack >= 0
        ok_count = isinstance(count, int) and not isinstance(count, bool) and count > 0
        if not (ok_pack and ok_count):
            raise ValueError(f"hardware.toml: [{key!r}] needs pack_uah (UAH, 0 or more) and pack_count (pieces, over 0)")
        out[" ".join(key.split()).lower()] = float(pack) / count
    return out


def unit_price(item: Item, prices: Mapping[str, float]) -> float | None:
    for key in (item.key, item.fallback):
        if key is not None and key.lower() in prices:
            return prices[key.lower()]
    return None


@dataclass
class Cost:
    total: float
    missing: list[str]               # items with no price, as written
    lines: list[tuple[str, int, float | None]]   # (item as written, count, UAH for them or None)


def cost(items: Iterable[tuple[Item, int]], prices: Mapping[str, float], times: int = 1) -> Cost:
    """The items' cost for `times` copies, the same item written twice summed."""
    merged: dict[str, tuple[Item, int]] = {}
    for item, count in items:
        known = merged.get(item.key)
        merged[item.key] = (known[0] if known else item, (known[1] if known else 0) + count * times)
    c = Cost(0.0, [], [])
    for item, count in merged.values():
        each = unit_price(item, prices)
        if each is None:
            c.missing.append(item.key)
            c.lines.append((item.key, count, None))
        else:
            c.total += each * count
            c.lines.append((item.key, count, each * count))
    return c


def summary(c: Cost) -> str:
    if not c.lines:
        return "none"
    parts = [f"{n} × {key}" + (f" {uah:.0f} UAH" if uah is not None else " (no price)") for key, n, uah in c.lines]
    return ", ".join(parts) + f"; ≈ {c.total:.0f} UAH at hardware.toml prices"


def cuts_holes(marks: Iterable) -> bool:
    """Whether the build's role marks come from the fastener or magnet helpers."""
    return any(str(getattr(m, "source", "")).startswith(HELPER_SOURCES) for m in marks)
