"""A lattice graded by stress: how dense a cell must be to carry the stress there.

A cellular solid of relative density ρ (its share of solid) carries σ = C σs ρⁿ (Gibson and Ashby,
Ashby 2006): C 0.3, n 1.5 for bending-dominated cells (organic, a hex panel loaded in its plane
off its bar axes). So a point at stress σ needs ρ = (SF σ / (C σs))^(1/n), clamped to 0..1. A hex
lattice of pitch L with bars t has ρ = 1 − (1 − t/L)², which gives the bar for a density. The
lattice's field(x, y, z) is that bar on the lattice's bar_min..bar_max range. C and n are
UNVERIFIED for printed cells until the bend coupon's series C. The bar is sized for a pitch of
`cell`: organic seeds spread wider where the field is low, so there the real density is lower than
assumed (the peak, at field 1, is exact).
"""

from __future__ import annotations

from typing import Callable

import numpy as np

C_BENDING = 0.3
N_BENDING = 1.5
C_STRETCH = 1 / 3            # stretch-dominated cells (a triangulated web): σ/σs ≈ ρ/3
N_STRETCH = 1.0


def required_density(stress: np.ndarray, strength: float, *, safety: float, c: float = C_BENDING,
                     n: float = N_BENDING) -> np.ndarray:
    """ρ/ρs a bending-dominated cell needs at `stress` (MPa) with the solid's `strength`, clamped 0..1."""
    rho = (safety * np.maximum(np.asarray(stress, float), 0.0) / (c * strength)) ** (1.0 / n)
    return np.clip(rho, 0.0, 1.0)


def hex_bar(rho: float, cell: float) -> float:
    """The bar of a hex lattice of pitch `cell` whose relative density is `rho`."""
    return cell * (1.0 - np.sqrt(1.0 - min(max(rho, 0.0), 1.0)))


def tri_bar(rho: float, side: float) -> float:
    """The bar of a triangle lattice of side `side` whose relative density is `rho` (the hole is a
    triangle of side − √3 · bar)."""
    return side * (1.0 - np.sqrt(1.0 - min(max(rho, 0.0), 1.0))) / np.sqrt(3.0)


def stress_field_for_lattice(sample: Callable[[np.ndarray], np.ndarray], strength: float, *, safety: float,
                             cell: float, bar_min: float, bar_max: float,
                             kind: str = "hex") -> Callable[[float, float, float], float]:
    """The lattice's field(x, y, z) -> 0..1 from a stress sampler (points (k, 3) -> MPa): the bar the
    stress needs, placed on bar_min..bar_max. kind "hex" (and Voronoi organic): bending-dominated cells;
    "tri" (and Delaunay organic): stretch-dominated."""
    span = max(bar_max - bar_min, 1e-9)
    c, n, bar_of = (C_STRETCH, N_STRETCH, tri_bar) if kind == "tri" else (C_BENDING, N_BENDING, hex_bar)

    def field(x: float, y: float, z: float) -> float:
        stress = sample(np.array([[x, y, z]], float))
        rho = float(required_density(stress, strength, safety=safety, c=c, n=n)[0])
        return float(min(max((bar_of(rho, cell) - bar_min) / span, 0.0), 1.0))

    return field
