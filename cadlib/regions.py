"""Where a part is held, as regions of space: a bore a screw goes through, a flat side on a wall, a box.

A model's SUPPORT may list regions instead of the beam sides "-x" / ("-x", "+x"):

    from cadlib.regions import hole, face, box
    SUPPORT = [hole((0, -20, 40), axis="x", d=5.5), hole((0, 20, 40), axis="x", d=5.5)]
    SUPPORT = face("-z", fix="z")          # rests on a shelf: held up and down only

Every point of the part inside a region is held (in the directions of `fix`, all three by default).
The FEA check (cadlib.fea) and the topology optimiser (cadlib.topology) hold the same points. The
beam estimate needs a beam axis and says so for a region support.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .checks import down_vector

AXES = "xyz"


def _fix(fix: str) -> tuple[int, ...]:
    fix = fix.lower()
    if not fix or any(c not in AXES for c in fix) or len(set(fix)) != len(fix):
        raise ValueError(f"fix {fix!r}: the held directions, some of \"xyz\" (\"xyz\" holds every way)")
    return tuple(sorted(AXES.index(c) for c in fix))


@dataclass(frozen=True)
class Region:
    """Base: `contains(points, bounds, grow)` says which points (n, 3) lie in the region grown by
    `grow` mm; `bounds` (lo, hi) is the part's box (a face region needs it). `fix` holds components."""

    fix: tuple[int, ...]

    def contains(self, points: np.ndarray, bounds, grow: float = 0.0) -> np.ndarray:  # pragma: no cover
        raise NotImplementedError

    def describe(self) -> str:  # pragma: no cover
        raise NotImplementedError


@dataclass(frozen=True)
class Hole(Region):
    centre: tuple[float, float, float]
    axis: tuple[float, float, float]
    d: float
    length: float | None

    def contains(self, points, bounds, grow=0.0):
        p = np.asarray(points, float) - np.asarray(self.centre)
        a = np.asarray(self.axis)
        along = p @ a
        radial = np.linalg.norm(p - along[:, None] * a, axis=1)
        inside = radial <= self.d / 2 + grow
        if self.length is not None:
            inside &= np.abs(along) <= self.length / 2 + grow
        return inside

    def describe(self):
        return f"bore Ø{self.d:g} at {tuple(round(c, 2) for c in self.centre)}"


@dataclass(frozen=True)
class Face(Region):
    side: str
    depth: float

    def contains(self, points, bounds, grow=0.0):
        v = down_vector(self.side)                      # the outward normal of that side
        s = np.asarray(points, float) @ v
        lo, hi = (np.asarray(b, float) for b in bounds)
        corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        edge = float((corners @ v).max())
        return s >= edge - self.depth - grow

    def describe(self):
        return f"the {self.side} side"


@dataclass(frozen=True)
class Box(Region):
    lo: tuple[float, float, float]
    hi: tuple[float, float, float]

    def contains(self, points, bounds, grow=0.0):
        p = np.asarray(points, float)
        return np.all((p >= np.asarray(self.lo) - grow) & (p <= np.asarray(self.hi) + grow), axis=1)

    def describe(self):
        return f"the box {self.lo}..{self.hi}"


def _point(v, what: str) -> tuple[float, float, float]:
    a = np.asarray(v, float)
    if a.shape != (3,) or not np.all(np.isfinite(a)):
        raise ValueError(f"{what} {v!r}: expected (x, y, z) in mm")
    return tuple(float(c) for c in a)


def hole(centre, axis="z", d: float = 5.0, length: float | None = None, fix: str = "xyz") -> Hole:
    """The part is held by a screw or pin through a bore of diameter d (the bore's wall is held).
    `length` None: the whole bore along its axis."""
    if not d > 0:
        raise ValueError(f"hole d {d!r}: a diameter above 0 in mm")
    return Hole(_fix(fix), _point(centre, "hole centre"), tuple(float(c) for c in down_vector(axis)), float(d),
                None if length is None else float(length))


def face(side: str, depth: float = 0.0, fix: str = "xyz") -> Face:
    """The part is held over its whole `side` ("-x": the side facing -X), to `depth` mm into it."""
    down_vector(side)
    if not isinstance(side, str):
        raise ValueError(f"face side {side!r}: one of -x, +x, -y, +y, -z, +z")
    return Face(_fix(fix), side.strip().lower(), float(depth))


def box(lo, hi, fix: str = "xyz") -> Box:
    """The part is held wherever it lies inside the box lo..hi (mm)."""
    lo, hi = _point(lo, "box lo"), _point(hi, "box hi")
    if not all(a < b for a, b in zip(lo, hi)):
        raise ValueError(f"box {lo}..{hi}: lo must be below hi on every axis")
    return Box(_fix(fix), lo, hi)
