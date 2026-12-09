"""Customer price for an order (roadmap C5): design level + print cost with a margin + hardware +
finishing, raised to the minimum order, plus rush, rounded up.

The numbers live in printer.toml `[pricing]`; the print cost comes from the slices (bambu-mcp,
copied into the brief by hand or by Claude) or, before slicing, from the parts' estimated grams.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

KEYS = ("levels", "margin", "minimum_uah", "rush", "preliminary_uah_per_g", "round_to_uah")


@dataclass(frozen=True)
class Pricing:
    levels: dict[str, int]
    margin: float
    minimum_uah: int
    rush: float
    preliminary_uah_per_g: float
    round_to_uah: int


@dataclass
class Quote:
    total: int
    firm: bool                     # print cost from the slices (True) or from estimated grams (False)
    lines: list[tuple[str, float]] = field(default_factory=list)   # (label, UAH) in order, for the breakdown


def _number(name: str, value, minimum: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < minimum:
        raise ValueError(f"{name} must be a number of at least {minimum:g}, got {value!r}")
    return float(value)


def load_pricing(data: dict) -> Pricing:
    """`[pricing]` from printer.toml (the parsed table); ValueError naming a missing or bad key."""
    missing = [k for k in KEYS if k not in data]
    if missing:
        raise ValueError(f"printer.toml [pricing] has no {', '.join(missing)}")
    levels = data["levels"]
    if not isinstance(levels, dict) or not levels:
        raise ValueError("printer.toml [pricing] levels must be a table, e.g. { file = 0, simple = 200 }")
    round_to = _number("round_to_uah", data["round_to_uah"], 1)
    if round_to != int(round_to):
        raise ValueError("printer.toml [pricing] round_to_uah must be a whole number")
    return Pricing(
        levels={str(k): int(_number(f"levels.{k}", v)) for k, v in levels.items()},
        margin=_number("margin", data["margin"]),
        minimum_uah=int(_number("minimum_uah", data["minimum_uah"])),
        rush=_number("rush", data["rush"]),
        preliminary_uah_per_g=_number("preliminary_uah_per_g", data["preliminary_uah_per_g"]),
        round_to_uah=int(round_to),
    )


def quote(p: Pricing, level: str, print_cost: float, firm: bool, hardware: float = 0.0,
          finishing: float = 0.0, rush: bool = False, parts_hardware: float = 0.0) -> Quote:
    """The order's price in whole UAH with its breakdown. ValueError for an unknown level or a bad sum."""
    if level not in p.levels:
        raise ValueError(f"design_level {level!r}: use one of {', '.join(p.levels)} (printer.toml [pricing] levels)")
    print_cost = _number("print_cost_uah", print_cost)
    hardware = _number("hardware_uah", hardware)
    parts_hardware = _number("hardware from the models", parts_hardware)
    finishing = _number("finishing_uah", finishing)
    q = Quote(total=0, firm=firm)
    design = float(p.levels[level])
    margin = print_cost * p.margin
    q.lines += [(f"design ({level})", design),
                (f"print ({'from the slices' if firm else 'preliminary, from estimated grams'})", print_cost),
                (f"margin on print ({p.margin * 100:g} %)", margin)]
    if parts_hardware:
        q.lines.append(("hardware from the models", parts_hardware))
    if hardware:
        q.lines.append(("hardware", hardware))
    if finishing:
        q.lines.append(("finishing", finishing))
    subtotal = design + print_cost + margin + parts_hardware + hardware + finishing
    if subtotal < p.minimum_uah:
        q.lines.append((f"raised to the minimum order ({p.minimum_uah} UAH)", p.minimum_uah - subtotal))
        subtotal = float(p.minimum_uah)
    if rush:
        q.lines.append((f"rush ({p.rush * 100:g} %)", subtotal * p.rush))
        subtotal *= 1 + p.rush
    # round up to the step; the small epsilon keeps 120.0000000001 from becoming 130
    q.total = int(math.ceil(subtotal / p.round_to_uah - 1e-9) * p.round_to_uah)
    if q.total != subtotal:
        q.lines.append((f"rounded up to {p.round_to_uah} UAH", q.total - subtotal))
    return q
