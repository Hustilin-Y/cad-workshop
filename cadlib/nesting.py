"""Parts sharing a plate by their outlines on the bed, not by their boxes.

`cadlib.plate` packs the parts' boxes. That wastes the empty corners of a part: the space beside an
arch, inside a ring, under an L. `gather` takes the plates the boxes gave and empties the emptiest
ones: each of their parts is rasterised (its shadow on the bed), grown by its halo, turned in plan by
the angles of printer.toml [plate] and put into the free room of another plate, where it keeps the
whole block smallest. A part may land in another part's recess or hole. Turning in plan keeps the
print orientation: the side on the bed stays on the bed.

Everything errs to the safe side: a shadow is never under-reported (`footprint`), and the parts
already placed are grown by one more cell than their halo, for the half cell their place is rounded by.
"""

from __future__ import annotations

import math

import numpy as np


def turned(mesh, angle_deg: float):
    """The mesh turned in plan by `angle_deg` about Z (a copy; the same mesh for 0)."""
    import trimesh

    if angle_deg % 360 == 0:
        return mesh
    m = mesh.copy()
    m.apply_transform(trimesh.transformations.rotation_matrix(math.radians(angle_deg), (0, 0, 1)))
    return m


def _rotated_xy(mesh, angle_deg: float) -> np.ndarray:
    v = np.asarray(mesh.vertices, dtype=float)[:, :2]
    quarter, rest = divmod(angle_deg % 360, 90)
    if rest == 0:   # exact for the quarter turns: a box stays a box to the last digit
        c, s = ((1, 0), (0, 1), (-1, 0), (0, -1))[int(quarter)]
    else:
        a = math.radians(angle_deg)
        c, s = math.cos(a), math.sin(a)
    return v @ np.array([[c, s], [-s, c]], dtype=float)


def footprint(xy: np.ndarray, faces: np.ndarray, cell: float) -> np.ndarray:
    """The shadow of the triangles (`xy`: vertex XY, `faces`: index triples) on a grid of `cell` mm,
    `mask[row, col]` with row 0 at the lowest Y, grown by one cell all round, so it never
    under-reports the part. The grid's origin is the vertices' lowest X and Y minus one cell. Every
    triangle counts, so an open mesh or a mesh of several bodies (a part in colours) casts its whole
    shadow too. Triangles with every edge shorter than a cell are marked by their corners (the growth
    covers the rest of them); the larger ones are drawn."""
    from PIL import Image, ImageDraw
    from scipy import ndimage

    lo = xy.min(axis=0) - cell
    hi = xy.max(axis=0) + cell
    w = int(math.ceil((hi[0] - lo[0]) / cell)) + 1
    h = int(math.ceil((hi[1] - lo[1]) / cell)) + 1
    pts = (xy - lo) / cell
    tri = pts[faces]
    edges = np.abs(tri - np.roll(tri, 1, axis=1)).max(axis=(1, 2))
    small = edges < 1.0
    img = Image.new("1", (w, h), 0)
    draw = ImageDraw.Draw(img)
    for t in tri[~small]:
        draw.polygon([tuple(p) for p in t], fill=1, outline=1)
    mask = np.array(img, dtype=bool)
    corners = np.floor(tri[small].reshape(-1, 2)).astype(int)
    mask[np.clip(corners[:, 1], 0, h - 1), np.clip(corners[:, 0], 0, w - 1)] = True
    return ndimage.binary_dilation(mask, structure=np.ones((3, 3), dtype=bool))


def _grown(mask: np.ndarray, cells: int) -> np.ndarray:
    """The mask grown by `cells` in every direction (a disc), on a canvas `cells` wider all round."""
    from scipy import ndimage

    if cells <= 0:
        return mask
    padded = np.pad(mask, cells)
    return ndimage.distance_transform_edt(~padded) <= cells


class _Shadows:
    """The shadows of the meshes at the angles asked, each drawn once: copies of a part in a kit
    share one mesh, and so one shadow."""

    def __init__(self, cell: float):
        self.cell = cell
        self._made: dict[tuple[int, float], tuple[np.ndarray, np.ndarray]] = {}

    def of(self, mesh, angle: float) -> tuple[np.ndarray, np.ndarray]:
        """(mask, the turned mesh's box centre in mm from the mask's corner)."""
        key = (id(mesh), angle % 360)
        if key not in self._made:
            xy = _rotated_xy(mesh, angle)
            mask = footprint(xy, np.asarray(mesh.faces), self.cell)
            self._made[key] = (mask, (xy.max(axis=0) - xy.min(axis=0)) / 2 + self.cell)
        return self._made[key]


def fill(mesh, cell: float, shadows: _Shadows | None = None) -> float:
    """The share of the part's box in plan that its shadow covers: 1 for a box, less for an L or a ring."""
    mask, _ = (shadows or _Shadows(cell)).of(mesh, 0)
    return float(mask.sum()) / mask.size


def hollow(meshes, rules) -> bool:
    """Whether any of the meshes leaves enough of its box in plan empty for nesting by outlines."""
    shadows = _Shadows(rules.outline_cell_mm)
    return any(fill(m, rules.outline_cell_mm, shadows) < rules.outline_fill_max
               for m in {id(m): m for m in meshes}.values())


def gather(meshes, halos, brims, turnable, plates, bed_xy, margin, rules):
    """Fewer plates by the parts' outlines.

    `plates`: per plate, {mesh index: (angle in degrees the mesh is turned in plan by, the centre of
    the turned mesh's box on the bed)}, as the boxes were packed. `halos`, `brims`, `turnable`: per
    mesh, as `cadlib.plate.Item` holds them. `rules`: `cadlib.plate.Rules` (the raster cell, the
    angles to try, the bed regions to avoid, and how hollow a part must be for this to be tried).

    The emptiest plate's parts are put into the others' free room, largest first, each where the
    plate's block stays smallest; when all of them find room the plate is gone and the next one is
    tried, otherwise the plates stay as they were. Returns (the plates in the same form, how many
    plates went away); a plate that took parts is centred on the bed again."""
    from scipy.signal import fftconvolve

    if len(plates) < 2:
        return plates, 0
    cell = rules.outline_cell_mm
    shadows = _Shadows(cell)
    nx = int(math.floor((bed_xy[0] - 2 * margin) / cell))
    ny = int(math.floor((bed_xy[1] - 2 * margin) / cell))
    pad = max(int(math.ceil(h / cell)) for h in halos) + 2   # the halos may hang over the usable bed
    blocked = np.zeros((ny + 2 * pad, nx + 2 * pad), dtype=bool)
    for x0, y0, x1, y1 in rules.exclude_mm:
        c0, c1 = int(math.floor((x0 - margin) / cell)) + pad, int(math.ceil((x1 - margin) / cell)) + pad
        r0, r1 = int(math.floor((y0 - margin) / cell)) + pad, int(math.ceil((y1 - margin) / cell)) + pad
        blocked[max(r0, 0):max(r1, 0), max(c0, 0):max(c1, 0)] = True

    grown: dict[tuple[int, float, int], np.ndarray] = {}

    def grow(i, angle, q):
        key = (id(meshes[i]), angle % 360, q)
        if key not in grown:
            grown[key] = _grown(shadows.of(meshes[i], angle)[0], q)
        return grown[key]

    def stamp(canvas, i, angle, centre):
        """The part's shadow with its halo (and a cell for the rounding) onto the canvas; its box in cells."""
        mask, offset = shadows.of(meshes[i], angle)
        col = int(round((centre[0] - offset[0] - margin) / cell)) + pad
        row = int(round((centre[1] - offset[1] - margin) / cell)) + pad
        q = int(math.ceil(halos[i] / cell)) + 1
        big = grow(i, angle, q)
        r0, c0 = row - q, col - q
        rs, cs = max(r0, 0), max(c0, 0)
        re, ce = min(r0 + big.shape[0], canvas.shape[0]), min(c0 + big.shape[1], canvas.shape[1])
        canvas[rs:re, cs:ce] |= big[rs - r0:re - r0, cs - c0:ce - c0]
        return (col, row, col + mask.shape[1], row + mask.shape[0])

    def shadow_area(plate) -> float:
        return sum(float(shadows.of(meshes[i], a)[0].sum()) for i, (a, _) in plate.items())

    def shifts(plate):
        """Where a plate's block may stand while parts are added: pushed into each corner of the
        usable bed (a part beside it then has the whole slack on one side), as it is with bed
        regions to avoid. In mm, the low corner first."""
        if rules.exclude_mm:
            return [(0.0, 0.0)]
        lo = np.min([np.asarray(c) - shadows.of(meshes[i], a)[1] for i, (a, c) in plate.items()], axis=0)
        hi = np.max([np.asarray(c) + shadows.of(meshes[i], a)[1] for i, (a, c) in plate.items()], axis=0)
        low = (margin - lo[0] + cell, margin - lo[1] + cell)
        high = (bed_xy[0] - margin - hi[0] - cell, bed_xy[1] - margin - hi[1] - cell)
        out = []
        for dx, dy in ((low[0], low[1]), (high[0], high[1]), (low[0], high[1]), (high[0], low[1])):
            if (dx, dy) not in out:
                out.append((dx, dy))
        return out

    plates = [dict(p) for p in plates]
    gone = 0
    while len(plates) > 1:
        victim = min(range(len(plates)), key=lambda k: (shadow_area(plates[k]), -k))
        others = [k for k in range(len(plates)) if k != victim]
        stands: dict[int, list[tuple[dict, np.ndarray, tuple]]] = {}   # plate -> (its parts shifted, canvas, block box)
        for k in others:
            stands[k] = []
            for dx, dy in shifts(plates[k]):
                parts = {i: (a, (c[0] + dx, c[1] + dy)) for i, (a, c) in plates[k].items()}
                canvas = blocked.copy()
                found = [stamp(canvas, i, a, c) for i, (a, c) in parts.items()]
                stands[k].append((parts, canvas, (min(f[0] for f in found), min(f[1] for f in found),
                                                  max(f[2] for f in found), max(f[3] for f in found))))
        moved = 0
        order = sorted(plates[victim], key=lambda i: (-float(shadows.of(meshes[i], 0)[0].sum()), i))
        for i in order:
            angles = rules.outline_angles_deg if turnable[i] else (0.0,)
            q = int(math.ceil(halos[i] / cell))
            b = int(math.ceil(brims[i] / cell))
            best = None
            for k in others:
                for stand, (_, canvas, box) in enumerate(stands[k]):
                    for rank, angle in enumerate(angles):
                        mask, offset = shadows.of(meshes[i], angle)
                        h, w = mask.shape
                        if h + 2 * b > ny or w + 2 * b > nx:
                            continue
                        big = grow(i, angle, q)
                        hits = fftconvolve(canvas.astype(np.float32), big[::-1, ::-1].astype(np.float32), mode="valid")
                        # hits[r, c]: the grown mask's corner at (r, c), so the mask's own corner at (r + q, c + q);
                        # the part with its brim stays on the usable bed
                        r_lo, r_hi = pad + b - q, pad + ny - h - b - q
                        c_lo, c_hi = pad + b - q, pad + nx - w - b - q
                        free = hits[r_lo:r_hi + 1, c_lo:c_hi + 1] < 0.5
                        rows, cols = np.nonzero(free)
                        if not len(rows):
                            continue
                        rows, cols = rows + r_lo + q, cols + c_lo + q
                        area = ((np.maximum(box[2], cols + w) - np.minimum(box[0], cols))
                                * (np.maximum(box[3], rows + h) - np.minimum(box[1], rows)))
                        j = np.lexsort((cols, rows, area))[0]
                        key = (int(area[j]) - (box[2] - box[0]) * (box[3] - box[1]), others.index(k), stand, rank,
                               int(rows[j]), int(cols[j]))
                        if best is None or key < best[0]:
                            centre = (margin + (int(cols[j]) - pad) * cell + float(offset[0]),
                                      margin + (int(rows[j]) - pad) * cell + float(offset[1]))
                            best = (key, k, stand, float(angle), centre)
            if best is None:
                break
            _, k, stand, angle, centre = best
            parts, canvas, box = stands[k][stand]
            found = stamp(canvas, i, angle, centre)
            parts[i] = (angle, centre)
            stands[k] = [(parts, canvas, (min(box[0], found[0]), min(box[1], found[1]),
                                          max(box[2], found[2]), max(box[3], found[3])))]
            moved += 1
        if moved < len(order):
            break
        for k in others:
            parts, _, box = stands[k][0]
            if len(parts) == len(plates[k]):
                continue          # took no part: it stays where it was
            dx = dy = 0.0
            if not rules.exclude_mm:   # centre the block of shadows on the bed again
                dx = (nx - (box[2] - pad) - (box[0] - pad)) / 2 * cell
                dy = (ny - (box[3] - pad) - (box[1] - pad)) / 2 * cell
            plates[k] = {i: (a, (c[0] + dx, c[1] + dy)) for i, (a, c) in sorted(parts.items())}
        del plates[victim]
        gone += 1
    return plates, gone
