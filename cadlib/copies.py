"""COPIES = N: one part printed N times on one plate, each copy its own object in the 3MF.

Bambu Studio labels the objects of a plate (M624/M625 around each in the G-code) only when the plate
holds more than one object, and only a labelled object can be skipped on the printer mid-print. So the
copies of a part are laid out here, never inside the model's build(p): build(p) returns one copy, its
checks, hints, loads, hardware and role map are those of one copy, and `cad.py build` writes the 3MF
with N objects placed on one plate (cadlib.export.write_plates_3mf).

Model settings, all optional:
- `COPIES`: 2..50 (1 or absent: one object, as before).
- `COPIES_GAP`: mm between neighbouring copies, never under two minimum walls (the nozzle would weld
  neighbours). By default the clearance rule of printer.toml [plate] (cadlib.plate): the comfortable
  gap while the copies fit the plate with it, less when they do not, down to the least the part's
  height, plastic and brim allow.
- `COPIES_STAGGER = True`: rows shifted by half a pitch (a hexagonal layout), for round parts. The
  pitch is then the circle round the part's footprint plus the gap, so neighbours never overlap
  whatever the footprint's shape.
"""

from __future__ import annotations

import math

from .config import Profile

MAX_COPIES = 50


def _is_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def count(value: object) -> int:
    """The model's COPIES checked: 1 when absent; ValueError outside 1..MAX_COPIES."""
    if value is None:
        return 1
    if not _is_int(value) or not 1 <= value <= MAX_COPIES:
        raise ValueError(f"COPIES must be a whole number 1..{MAX_COPIES}, got {value!r}")
    return int(value)


def gap_mm(value: object, profile: Profile) -> float | None:
    """The model's COPIES_GAP checked; None when absent (`place` then chooses the gap)."""
    least = 2 * profile.min_wall_mm
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"COPIES_GAP must be a number of mm, got {value!r}")
    if value < least:
        raise ValueError(f"COPIES_GAP {value} mm: the nozzle would weld neighbours, keep at least {least:g} mm "
                         "(two minimum walls)")
    return float(value)


def stagger(value: object) -> bool:
    """The model's COPIES_STAGGER checked: False when absent."""
    if value is None:
        return False
    if not isinstance(value, bool):
        raise ValueError(f"COPIES_STAGGER must be True or False, got {value!r}")
    return value


def footprint(xy) -> tuple[tuple[float, float], float]:
    """(extents along X and Y, the radius of the circle round them about the box's centre) of a part's
    points in plan, an (n, 2) array or anything numpy takes as one."""
    import numpy as np

    pts = np.asarray(xy, dtype=float)[:, :2]
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    radius = float(np.max(np.linalg.norm(pts - (lo + hi) / 2, axis=1)))
    return (float(hi[0] - lo[0]), float(hi[1] - lo[1])), radius


def layout(extents: tuple[float, float], radius: float, n: int, bed_xy: tuple[float, float], margin: float,
           gap: float, stagger: bool = False) -> list[tuple[float, float]]:
    """Centres on the bed (of the copies' boxes) for n copies of a part `extents` wide and deep, the
    block centred on the bed, filled in rows from the back left. ValueError naming how many fit when
    they don't fit the bed minus `margin` on each side."""
    usable_x, usable_y = bed_xy[0] - 2 * margin, bed_xy[1] - 2 * margin
    if stagger:
        d = 2 * radius
        pitch = d + gap
        dy = pitch * math.sqrt(3) / 2
        single = _along(usable_x, d, pitch)                    # one row: no shift
        per_row = _along(usable_x - pitch / 2, d, pitch)       # shifted rows need half a pitch more
        rows = _along(usable_y, d, dy)
        fit = max(single if rows >= 1 else 0, per_row * rows if per_row else 0)
        if n > fit:
            raise ValueError(_refusal(n, extents, usable_x, usable_y, fit, "staggered rows"))
        if n <= single:
            per_row, rows = n, 1
        else:
            rows = math.ceil(n / per_row)
        width = (min(n, per_row) - 1) * pitch + d + (pitch / 2 if rows > 1 else 0)
        height = (rows - 1) * dy + d
        x0, y0 = (bed_xy[0] - width) / 2 + d / 2, (bed_xy[1] + height) / 2 - d / 2
        out = []
        for k in range(n):
            r, i = divmod(k, per_row)
            out.append((x0 + i * pitch + (pitch / 2 if r % 2 else 0.0), y0 - r * dy))
        return out
    w, h = extents
    per_row = _along(usable_x, w, w + gap)
    rows = _along(usable_y, h, h + gap)
    fit = per_row * rows
    if n > fit:
        raise ValueError(_refusal(n, extents, usable_x, usable_y, fit, "rows"))
    rows = math.ceil(n / per_row)
    width = (min(n, per_row) - 1) * (w + gap) + w
    height = (rows - 1) * (h + gap) + h
    x0, y0 = (bed_xy[0] - width) / 2 + w / 2, (bed_xy[1] + height) / 2 - h / 2
    return [(x0 + (k % per_row) * (w + gap), y0 - (k // per_row) * (h + gap)) for k in range(n)]


def gaps(height: float, profile: Profile, hints: dict | None = None) -> tuple[list[float], float]:
    """(the gaps between the copies' boxes to try when the model gives none, the widest first; the
    room each copy's brim takes at the bed's edge): the plate rule of printer.toml [plate] for a
    part `height` mm tall with these PRINT_HINTS (its plastic and brim)."""
    from . import plate

    r = plate.rules(profile, (hints or {}).get("material"))
    out = []
    for level in plate.gap_levels(r):
        ring, brim = plate.halo(height, hints, profile, r, level)
        if 2 * ring not in out:
            out.append(2 * ring)
    return out, brim


def place(extents: tuple[float, float], radius: float, height: float, n: int, profile: Profile,
          gap: float | None, stagger: bool = False, hints: dict | None = None) -> tuple[float, list[tuple[float, float]]]:
    """(the gap used, the copies' centres on the bed): `layout` with the model's `gap`, or, when it
    gives none, with the widest gap of the plate rule that still fits all `n`. ValueError naming how
    many fit with the tightest gap when they don't."""
    bed_xy, margin = tuple(profile.build_volume_mm[:2]), profile.bed_margin_mm
    if gap is not None:
        return gap, layout(extents, radius, n, bed_xy, margin, gap, stagger)
    tries, brim = gaps(height, profile, hints)
    for k, g in enumerate(tries):
        try:
            return g, layout(extents, radius, n, bed_xy, margin + brim, g, stagger)
        except ValueError:
            if k == len(tries) - 1:
                raise
    raise AssertionError("unreachable")


FIT_TOLERANCE_MM = 0.01   # a tessellated circle may reach a hair past its radius: a layout drawn to the edge still fits


def _along(room: float, size: float, pitch: float) -> int:
    """How many parts `size` long, each `pitch` after the last, fit in `room`."""
    if size > room + FIT_TOLERANCE_MM:
        return 0
    return int(math.floor((room - size + FIT_TOLERANCE_MM) / pitch)) + 1


def _refusal(n, extents, usable_x, usable_y, fit, how) -> str:
    return (f"{n} copies of {extents[0]:.0f} × {extents[1]:.0f} mm do not fit the {usable_x:.0f} × {usable_y:.0f} mm "
            f"plate in {how}: {fit} fit (fewer COPIES, a smaller COPIES_GAP"
            + (", or COPIES_STAGGER = True for a round part)" if how == "rows" else ")"))


def names(name: str, n: int) -> list[str]:
    """The 3MF objects' names: "<name> #1", "<name> #2", ..."""
    return [f"{name} #{k}" for k in range(1, n + 1)]


def identical(parts, volume_rel: float = 0.01, extent_mm: float = 0.1) -> bool:
    """Whether two or more meshes are copies of one another: the same volume and the same sorted
    extents, within the tolerances."""
    import numpy as np

    if len(parts) < 2:
        return False
    first = parts[0]
    size = np.sort(first.extents)
    vol = abs(float(first.volume))
    return all(abs(abs(float(m.volume)) - vol) <= volume_rel * vol
               and np.allclose(np.sort(m.extents), size, atol=extent_mm) for m in parts[1:])
