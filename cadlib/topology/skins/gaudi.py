"""gaudi skin: arches on the compression paths, ties where tension is needed (roadmap 7d).

The members come from the same least-volume truss inside the optimised outline as hitech (the plan's
stress-line tracer was set aside: on a voxel field the lines are noisy near the loads and supports,
and the truss gives each member's force exactly). Struts are drawn as arches: a circular bow of
BOW of their length, out from the structure's middle, as wide as their force and buckling need
(gaudi tapers them to TAPER at the ends); ties stay straight and thin. Every inside corner is then
rounded by a closing of the outline (FILLET of the widest member), the dialect's curved, cast look.

`ties=False` (the owner's second variant) asks for a compression-only truss: every member may only
push, so the shape is what arches alone can carry. When the supports cannot take a load that way, the
skin says so in a style note and falls back to arches with ties.
"""

from __future__ import annotations

import numpy as np

from . import TopoResult
from .hitech import Hitech

BOW = 0.07                  # a strut's bow, as a share of its length
TAPER = 0.8                 # a strut's width at its ends / at its middle (wider in the middle: it buckles there)
FILLET = 0.6                # inside corners rounded by this share of the widest member
POINTS = 16
JOINT_STEPS = 4.0           # a member costs this many grid steps more than hitech's: fewer, longer arches


class Gaudi(Hitech):
    name = "gaudi"
    joint = JOINT_STEPS

    def __init__(self, ties: bool = True):
        self.ties = ties
        self.name = "gaudi" if ties else "gaudi-arches"

    def __call__(self, result: TopoResult):
        from ..surface import solid_2d

        notes_extra = []
        if not self.ties:
            try:
                bars, loops, notes, d = self.bars(result, compression_only=True)
            except ValueError:
                notes_extra.append("gaudi: arches alone cannot carry these loads to the supports, ties added")
                bars, loops, notes, d = self.bars(result)
        else:
            bars, loops, notes, d = self.bars(result)
        centre = np.vstack(loops).mean(axis=0)
        outline = _draw(bars, centre, self.within)
        struts = sum(1 for *_, f in bars if f < 0)
        notes += notes_extra
        notes.append(f"gaudi: {struts} arches and {len(bars) - struts} ties inside the optimised outline "
                     f"(the least-volume truss, sized for ×{result.target:g}), inside corners rounded")
        return solid_2d(d, outline, result.domain, result.keep, result.avoid), notes


def _arch(a: np.ndarray, b: np.ndarray, w: float, centre: np.ndarray, within=None) -> np.ndarray:
    """A bowed strip from a to b, width w in the middle, TAPER·w at the ends, bowing away from `centre`,
    or the other way, or not at all, whichever first keeps its edges inside `within` (the design domain:
    the body is cut to it)."""
    ab = b - a
    length = float(np.linalg.norm(ab))
    u = ab / max(length, 1e-12)
    n = np.array([-u[1], u[0]])
    if (0.5 * (a + b) - centre) @ n < 0:
        n = -n
    t = np.linspace(0.0, 1.0, POINTS)
    for sign in (1.0, -1.0, 0.0):
        bow = sign * BOW * length * 4 * t * (1 - t)
        mid = a[None] + t[:, None] * ab[None] + bow[:, None] * n[None]
        edge = mid + np.sign(sign or 1.0) * (w / 2) * n[None]
        if within is None or sign == 0.0 or within(edge[1:-1]).all():
            break
    width = w * (TAPER + (1 - TAPER) * 4 * t * (1 - t))
    # the strip's normal follows the bowed centreline
    tang = np.gradient(mid, axis=0)
    tang /= np.linalg.norm(tang, axis=1, keepdims=True)
    side = np.column_stack([-tang[:, 1], tang[:, 0]]) * (width / 2)[:, None]
    return np.vstack([mid + side, (mid - side)[::-1]])


def _draw(bars, centre: np.ndarray, within=None) -> list[np.ndarray]:
    import manifold3d as mf

    parts = []
    widest = 0.0
    for a, b, w, f in bars:
        widest = max(widest, w)
        if f < 0:
            poly = _arch(a, b, w, centre, within)
        else:
            u = (b - a) / max(np.linalg.norm(b - a), 1e-12)
            n = np.array([-u[1], u[0]]) * w / 2
            poly = np.array([a + n, b + n, b - n, a - n])
        area = 0.5 * float(np.sum(poly[:, 0] * np.roll(poly[:, 1], -1) - np.roll(poly[:, 0], -1) * poly[:, 1]))
        if area < 0:
            poly = poly[::-1]
        parts.append(mf.CrossSection([poly.tolist()]))
        for end in (a, b):
            parts.append(mf.CrossSection.circle(w / 2, 24).translate((float(end[0]), float(end[1]))))
    union = mf.CrossSection.batch_boolean(parts, mf.OpType.Add)
    r = FILLET * widest
    union = union.offset(r, mf.JoinType.Round).offset(-r, mf.JoinType.Round)      # a closing: inside corners round
    return [np.asarray(lp, float) for lp in union.to_polygons() if len(lp) >= 3]
