"""Heights on whole layers: the slicer cuts every height into layers of `p.layer_mm`, so a fit-critical
height between two layers comes out a layer too thick or too thin. A lid 1.3 mm thick on 0.2 mm
layers prints 1.2 or 1.4, and a magnet pocket or a snap's undercut shifts with it.

    snap(z, p, how="up")            the nearest height on the layer grid: "up", "down" or "nearest"
    count(z, p)                     how many layers a height is (rounded)
    on_layers(z, p)                 True when z is a whole number of layers
    check_on_layers(p, LID_T=1.3)   for _validate: a ValueError naming each height off the grid, with
                                    the two whole-layer heights around it
    at_least(z, n, p, "FLOOR")      for _validate: a ValueError when z is under n layers

The layer is the profile's (`printer.toml`, per nozzle), so a nozzle change re-checks every height.

Layer lock: geometry built on the layer grid (a magnet pocket's depth, a bridge one layer thick, the
heights checked here) prints as designed only with that layer height. Such code calls
`lock(reason)`; the build collects the reasons (`drain_locks`) into the print manifest
(`profile.layer_mm`, `profile.layer_locked`), and bambu-mcp then slices every variant with that layer
instead of the one its print goal would pick, unless the owner names another.
"""

from __future__ import annotations

import math

from .config import Profile

TOL = 1e-6          # a height this close to the grid counts as on it (float noise)
HOWS = ("up", "down", "nearest")

_locks: list[str] = []   # reasons the current build's geometry needs its layer height


def lock(reason: str) -> None:
    """Record that the part being built needs the profile's layer height (see the module docstring)."""
    if reason not in _locks:
        _locks.append(reason)


def drain_locks() -> list[str]:
    """The reasons recorded since the last drain, in order; clears them (the build calls it around a model)."""
    out = list(_locks)
    _locks.clear()
    return out


def snap(z: float, p: Profile, how: str = "up") -> float:
    """z moved onto the layer grid: up (never thinner), down (never thicker) or to the nearest."""
    if how not in HOWS:
        raise ValueError(f"how {how!r}: {', '.join(HOWS)}")
    n = z / p.layer_mm
    whole = {"up": math.ceil(n - TOL), "down": math.floor(n + TOL), "nearest": round(n)}[how]
    return whole * p.layer_mm


def count(z: float, p: Profile) -> int:
    """How many layers a height is, rounded to the nearest whole layer."""
    return round(z / p.layer_mm)


def on_layers(z: float, p: Profile, tol: float = 0.01) -> bool:
    """True when z is within `tol` mm of a whole number of layers."""
    return abs(z - snap(z, p, "nearest")) <= tol


def check_on_layers(p: Profile, tol: float = 0.01, **heights: float) -> None:
    """For _validate: every named height must be a whole number of layers, else one ValueError listing
    them all with the whole-layer heights around each."""
    off = [f"{name} {z:g}: take {snap(z, p, 'down'):g} or {snap(z, p, 'up'):g}"
           for name, z in heights.items() if not on_layers(z, p, tol)]
    if off:
        raise ValueError(f"not on whole {p.layer_mm:g} mm layers, the slicer would round them: " + "; ".join(off))
    lock(f"fit heights on {p.layer_mm:g} mm layers: {', '.join(heights)}")


def at_least(z: float, n: int, p: Profile, name: str = "height") -> None:
    """For _validate: z must be at least n layers (a floor, a skin over a pocket)."""
    if z < n * p.layer_mm - TOL:
        raise ValueError(f"{name} {z:g} mm is under {n} layers of {p.layer_mm:g} mm ({n * p.layer_mm:g} mm)")
