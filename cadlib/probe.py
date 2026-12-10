"""Fit probe: only the slices of a part around its mating and thread faces, printed before the part.

A part that fits onto the customer's object is checked first with a probe that takes 10 to 15
minutes instead of the whole print (order readiness C4). The probe comes from the print-ready build:
its role map (`cadlib.rolemap`) already holds a box per group of `mating` or `thread` faces, in the
printed orientation, grown by `zone_margin_mm`. Here each box is grown by the probe's own margin,
boxes that meet are merged, and the part is cut to each box. A piece keeps the part's orientation and
its slicer settings, so the fit it shows is the fit the part will have; it only drops to the bed.

The cut faces are flat and lie on the bed or face up. A piece may still hold a bridge or an overhang
of the part itself: the probe's checks say so as the part's would.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import trimesh

from .mesh import drop_to_bed, intersect

MIN_VOLUME_MM3 = 1.0   # a box that catches less of the part than this gives no piece


@dataclass
class Box:
    lo: np.ndarray
    hi: np.ndarray
    zones: list[dict] = field(default_factory=list)

    def meets(self, other: "Box") -> bool:
        return bool(np.all(self.lo <= other.hi) and np.all(other.lo <= self.hi))

    def label(self) -> str:
        kinds = sorted({f"{z['role']}" + (f" {z['fit']}" if z.get("fit") else "") for z in self.zones})
        return ", ".join(kinds)


@dataclass
class Piece:
    mesh: trimesh.Trimesh
    box: Box
    z_from_mm: float          # where the piece was in the part, as printed
    z_to_mm: float


def boxes(zones: list[dict], grow_mm: float = 0.0) -> list[Box]:
    """A box per zone, grown by `grow_mm` on every side and kept above the bed, then merged while any
    two meet (a merged box is the bounding box of both). In the order of the zones' first box."""
    if grow_mm < 0:
        raise ValueError(f"the probe margin must not be negative, got {grow_mm:g} mm")
    out: list[Box] = []
    for z in zones:
        lo, hi = (np.asarray(v, dtype=float) for v in z["bbox_mm"])
        lo, hi = lo - grow_mm, hi + grow_mm
        lo[2] = max(lo[2], 0.0)
        out.append(Box(lo, hi, [z]))
    merged = True
    while merged:
        merged = False
        for i in range(len(out)):
            for j in range(i + 1, len(out)):
                if out[i].meets(out[j]):
                    a, b = out[i], out.pop(j)
                    out[i] = Box(np.minimum(a.lo, b.lo), np.maximum(a.hi, b.hi), a.zones + b.zones)
                    merged = True
                    break
            if merged:
                break
    return out


def pieces(mesh: trimesh.Trimesh, zones: list[dict], grow_mm: float = 0.0,
           height_mm: float | None = None) -> list[Piece]:
    """The part (as printed, bottom on Z = 0) cut to each merged box, each piece dropped to the bed.

    `height_mm`: keep only the lowest so many mm of each box as printed (a long thread is checked
    with a few turns)."""
    if height_mm is not None and height_mm <= 0:
        raise ValueError(f"the probe height must be positive, got {height_mm:g} mm")
    out = []
    for box in boxes(zones, grow_mm):
        hi = box.hi.copy()
        if height_mm is not None:
            hi[2] = min(hi[2], box.lo[2] + height_mm)
        tool = trimesh.creation.box(bounds=np.vstack((box.lo, hi)))
        try:
            cut = intersect(mesh, tool)
        except ValueError:   # cadlib.mesh: nothing left, the box misses the part
            continue
        if cut.is_empty or abs(float(cut.volume)) < MIN_VOLUME_MM3:
            continue
        z0, z1 = (float(v) for v in cut.bounds[:, 2])
        out.append(Piece(drop_to_bed(cut), box, z0, z1))
    return out


def share(pieces_: list[Piece], mesh: trimesh.Trimesh) -> float:
    """The probe's volume as a share of the whole part's."""
    whole = abs(float(mesh.volume))
    return sum(abs(float(p.mesh.volume)) for p in pieces_) / whole if whole else 0.0
