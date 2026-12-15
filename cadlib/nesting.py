"""Parts sharing a plate laid out by their outlines on the bed, not by their boxes.

`layout_plate` (cadlib.export) puts the parts' boxes in rows. That wastes the empty corners of a part:
the space beside an arch, inside a ring, under an L. `nest` rasterises each part's shadow on the bed and
places the parts one by one, largest first, turned in plan by a multiple of 45 degrees where that helps,
at the free spot that keeps the whole block smallest. A part may land in another part's recess or hole.
Turning in plan keeps the print orientation: the side on the bed stays on the bed.
"""

from __future__ import annotations

import math

import numpy as np

CELL_MM = 0.5          # raster cell; every outline is grown by one cell, so the raster never under-reports a part
NEST_GAP_MM = 5.0      # free plastic-to-plastic distance between nested parts on the bed
ANGLES = (0, 90, 180, 270, 45, 135, 225, 315)   # tried in this order; earlier angles win a tie


def turned(mesh, angle_deg: float):
    """The mesh turned in plan by `angle_deg` about Z (a copy; the same mesh for 0)."""
    import trimesh

    if angle_deg % 360 == 0:
        return mesh
    m = mesh.copy()
    m.apply_transform(trimesh.transformations.rotation_matrix(math.radians(angle_deg), (0, 0, 1)))
    return m


def _rotated_xy(mesh, angle_deg: float) -> np.ndarray:
    a = math.radians(angle_deg)
    c, s = math.cos(a), math.sin(a)
    v = np.asarray(mesh.vertices)[:, :2]
    return v @ np.array([[c, s], [-s, c]])


def footprint(xy: np.ndarray, faces: np.ndarray, cell: float = CELL_MM) -> np.ndarray:
    """The shadow of the triangles (`xy`: vertex XY, `faces`: index triples) on a grid of `cell` mm,
    `mask[row, col]` with row 0 at the lowest Y, grown by one cell all round. The grid's origin is the
    vertices' lowest X and Y minus one cell. Every triangle is drawn, so an open mesh or a mesh of
    several bodies (a part in colours) casts its whole shadow too."""
    from PIL import Image, ImageDraw
    from scipy import ndimage

    lo = xy.min(axis=0) - cell
    hi = xy.max(axis=0) + cell
    w = int(math.ceil((hi[0] - lo[0]) / cell)) + 1
    h = int(math.ceil((hi[1] - lo[1]) / cell)) + 1
    img = Image.new("1", (w, h), 0)
    draw = ImageDraw.Draw(img)
    pts = (xy - lo) / cell
    tri = pts[faces]
    area2 = np.abs((tri[:, 1, 0] - tri[:, 0, 0]) * (tri[:, 2, 1] - tri[:, 0, 1])
                   - (tri[:, 2, 0] - tri[:, 0, 0]) * (tri[:, 1, 1] - tri[:, 0, 1]))
    for t in tri[area2 > 1e-9]:
        draw.polygon([tuple(p) for p in t], fill=1, outline=1)
    mask = np.array(img, dtype=bool)
    return ndimage.binary_dilation(mask, structure=np.ones((3, 3), dtype=bool))


def _disk(radius_cells: int) -> np.ndarray:
    r = radius_cells
    y, x = np.ogrid[-r:r + 1, -r:r + 1]
    return x * x + y * y <= r * r


def nest(meshes, bed_xy: tuple[float, float], margin: float, gap: float = NEST_GAP_MM,
         cell: float = CELL_MM, angles=ANGLES) -> list[tuple[float, tuple[float, float]]]:
    """Places the meshes (each turned as printed, any position) on one bed by their outlines.

    Returns per mesh, in the given order, (angle in degrees to turn it in plan by, the centre of the
    turned mesh's box on the bed), ready for `turned` and `write_plates_3mf(..., layouts=)`. The parts
    keep `gap` mm apart and stay `margin` mm inside the bed's edge; the block is centred on the bed.
    Raises ValueError when they don't fit."""
    from scipy import ndimage
    from scipy.signal import fftconvolve

    nx = int(math.floor((bed_xy[0] - 2 * margin) / cell))
    ny = int(math.floor((bed_xy[1] - 2 * margin) / cell))
    occupied = np.zeros((ny, nx), dtype=bool)
    grow = _disk(max(1, int(math.ceil(gap / cell))))
    box = None                      # the placed block's box in cells: x0, y0, x1, y1
    placed: dict[int, tuple] = {}   # mesh index -> (angle, col, row, mask, centre offset in mm)

    # largest shadow first: big parts take the bed, small ones fill what is left
    shadows = [footprint(np.asarray(m.vertices)[:, :2], np.asarray(m.faces), cell).sum() for m in meshes]
    order = sorted(range(len(meshes)), key=lambda i: -shadows[i])
    for i in order:
        mesh = meshes[i]
        blocked = ndimage.binary_dilation(occupied, structure=grow) if box else occupied
        best = None
        for rank, angle in enumerate(angles):
            xy = _rotated_xy(mesh, angle)
            mask = footprint(xy, np.asarray(mesh.faces), cell)
            h, w = mask.shape
            if h > ny or w > nx:
                continue
            if box:
                hits = fftconvolve(blocked.astype(np.float32), mask[::-1, ::-1].astype(np.float32), mode="valid")
                free = hits < 0.5
            else:
                free = np.ones((ny - h + 1, nx - w + 1), dtype=bool)
            rows, cols = np.nonzero(free)
            if not len(rows):
                continue
            if box:
                x0 = np.minimum(box[0], cols)
                y0 = np.minimum(box[1], rows)
                x1 = np.maximum(box[2], cols + w)
                y1 = np.maximum(box[3], rows + h)
                area = (x1 - x0) * (y1 - y0)
            else:
                area = np.full(len(rows), w * h)
            k = np.lexsort((cols, rows, area))[0]
            key = (int(area[k]), rank, int(rows[k]), int(cols[k]))
            if best is None or key < best[0]:
                lo = xy.min(axis=0) - cell
                ext = xy.max(axis=0) - xy.min(axis=0)
                # the turned mesh's box centre, in mm from the mask's corner
                offset = (xy.min(axis=0) - lo) + ext / 2
                best = (key, angle, int(cols[k]), int(rows[k]), mask, offset)
        if best is None:
            what = f"part {i + 1} of {len(meshes)}"
            raise ValueError(f"{what} has no room left on the {bed_xy[0] - 2 * margin:.0f} × "
                             f"{bed_xy[1] - 2 * margin:.0f} mm plate, even fitted into the others' outlines")
        _, angle, col, row, mask, offset = best
        h, w = mask.shape
        occupied[row:row + h, col:col + w] |= mask
        box = (col, row, col + w, row + h) if box is None else (
            min(box[0], col), min(box[1], row), max(box[2], col + w), max(box[3], row + h))
        placed[i] = (angle, col, row, offset)

    # centre the block on the bed
    shift_x = ((nx - (box[2] - box[0])) / 2 - box[0]) * cell
    shift_y = ((ny - (box[3] - box[1])) / 2 - box[1]) * cell
    out = []
    for i in range(len(meshes)):
        angle, col, row, offset = placed[i]
        cx = margin + col * cell + offset[0] + shift_x
        cy = margin + row * cell + offset[1] + shift_y
        out.append((float(angle), (float(cx), float(cy))))
    return out
