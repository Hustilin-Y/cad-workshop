"""The printed shell and infill a load check assumes: walls, top and bottom skins, sparse infill.

A print is not solid: the slicer lays `walls` perimeters along every side, `top`/`bottom` solid layers
over and under, and a sparse infill inside. The load checks take the shell from the part's print goal
(the weakest variant bambu-mcp may pick for it, mirrored in printer.toml [shell.<goal>]) or from
explicit `walls` / `infill_pct` hints, and treat the infill as a softer core: its modulus share
(infill density)^modulus_exp (Gibson-Ashby, a bending-dominated cell: UNVERIFIED for a printed gyroid
until the bend coupon's series C). The core adds stiffness only: the infill cracking first does not
break the part, the shell's outer fibres do.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from .config import PRINTER_TOML, Profile


@dataclass(frozen=True)
class Shell:
    walls: int
    wall_mm: float             # shell depth from a side face (the perimeters), mm
    top_mm: float              # top skin, mm
    bottom_mm: float           # bottom skin, mm
    infill: float              # sparse infill density, 0..1
    core_e: float              # the core's modulus as a share of the solid's
    source: str                # what it was taken from, for the report

    @property
    def solid(self) -> bool:
        return self.infill >= 1.0

    def describe(self) -> str:
        return (f"{self.walls} walls ({self.wall_mm:.1f} mm), skins {self.top_mm:.1f} / {self.bottom_mm:.1f} mm, "
                f"{100 * self.infill:.0f}% infill ({self.source})")


def _data(path: Path) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def side_depth(walls: int, p: Profile) -> float:
    """How deep `walls` perimeters reach in from a side face: half a wall of 2 × walls lines."""
    from .vessel import _spacing

    if walls < 1:
        return 0.0
    ow, iw = p.outer_wall_line_mm, p.inner_wall_line_mm
    if walls == 1:
        return ow
    both = ow + (_spacing(ow, p) + _spacing(iw, p)) + (2 * walls - 3) * _spacing(iw, p)
    return both / 2


def shell_of(hints: dict | None, p: Profile, path: Path = PRINTER_TOML) -> Shell:
    """The shell for a part's PRINT_HINTS: the goal's (the weakest of several goals), else the explicit
    walls / infill_pct hints over the default goal's."""
    data = _data(path)
    table = data.get("shell", {})
    infill_cfg = data.get("infill", {})
    hints = hints or {}
    goal = hints.get("goal")
    goals = [goal] if isinstance(goal, str) else list(goal or [])
    default = str(table.get("default_goal", "balanced"))
    picked = [g for g in goals if g in table] or [default]
    rows = [table.get(g, {}) for g in picked]
    walls = min(int(r.get("walls", 2)) for r in rows)
    infill_pct = min(float(r.get("infill_pct", 15)) for r in rows)
    top = min(int(r.get("top_layers", 5)) for r in rows)
    bottom = min(int(r.get("bottom_layers", 3)) for r in rows)
    unknown = [g for g in goals if g not in table]
    source = f"{'/'.join(picked)} goal" + ("" if goals else ", no goal given")
    if unknown:
        source += f", {'/'.join(map(str, unknown))} not in [shell] of printer.toml"

    if not goals:
        if "walls" in hints:
            walls, source = int(hints["walls"]), "PRINT_HINTS"
        if "infill_pct" in hints:
            infill_pct, source = float(hints["infill_pct"]), "PRINT_HINTS"
    rho = infill_pct / 100
    exp = float(infill_cfg.get("modulus_exp", 2.0))
    return Shell(walls, side_depth(walls, p), top * p.layer_mm, bottom * p.layer_mm, rho,
                 1.0 if rho >= 1 else rho ** exp, source)


def solid_shell() -> Shell:
    return Shell(0, 0.0, 0.0, 0.0, 1.0, 1.0, "solid")
