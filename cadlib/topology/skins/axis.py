"""The centrelines of an optimised outline: its members as polylines with their widths (roadmap 7d).

The outline is rasterised, thinned to one-pixel lines (Zhang and Suen 1984, "A fast parallel algorithm
for thinning digital patterns", CACM 27), and the lines are cut into branches at their ends and
junctions. Each branch is smoothed and resampled; its width at each point is twice the distance to the
outline's edge (a Euclidean distance transform). A lattice skin chains cells along these branches
(`cadlib.style.strip.strip_lattice`), so a slender post or arm gets cells that fit its width.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage

RASTER_MM = 0.5             # the outline's raster
SAMPLE_MM = 2.0             # branch points every this far
SMOOTH_POINTS = 3           # moving average over this many raster points (each side)

_OFFS = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)]   # p2..p9, clockwise from north


def thin(img: np.ndarray) -> np.ndarray:
    """Zhang-Suen thinning of a boolean image to one-pixel lines."""
    a = img.astype(np.uint8).copy()
    while True:
        changed = False
        for step in (0, 1):
            pad = np.pad(a, 1)
            n = [pad[1 + di: pad.shape[0] - 1 + di, 1 + dj: pad.shape[1] - 1 + dj] for di, dj in _OFFS]
            b = sum(x.astype(int) for x in n)
            seq = n + [n[0]]
            trans = sum(((seq[k] == 0) & (seq[k + 1] == 1)).astype(int) for k in range(8))
            p2, p4, p6, p8 = n[0], n[2], n[4], n[6]
            if step == 0:
                cond = ((p2 * p4 * p6) == 0) & ((p4 * p6 * p8) == 0)
            else:
                cond = ((p2 * p4 * p8) == 0) & ((p2 * p6 * p8) == 0)
            kill = (a == 1) & (b >= 2) & (b <= 6) & (trans == 1) & cond
            if kill.any():
                a[kill] = 0
                changed = True
        if not changed:
            return a.astype(bool)


def _neighbours(skel: np.ndarray, i: int, j: int) -> list[tuple[int, int]]:
    out = []
    for di, dj in _OFFS:
        a, b = i + di, j + dj
        if 0 <= a < skel.shape[0] and 0 <= b < skel.shape[1] and skel[a, b]:
            out.append((a, b))
    return out


def branches(loops: list[np.ndarray], *, min_length: float = 0.0) -> list[tuple[np.ndarray, np.ndarray]]:
    """[(points (k, 2) mm, widths (k,) mm)] of the outline's members, at least `min_length` long."""
    from matplotlib.path import Path

    pts = np.vstack(loops)
    lo = pts.min(axis=0) - 2 * RASTER_MM
    hi = pts.max(axis=0) + 2 * RASTER_MM
    xs = np.arange(lo[0], hi[0], RASTER_MM)
    ys = np.arange(lo[1], hi[1], RASTER_MM)
    gx, gy = np.meshgrid(xs, ys, indexing="ij")
    grid = np.column_stack([gx.ravel(), gy.ravel()])
    inside = np.zeros(len(grid), bool)
    for lp in loops:
        inside ^= Path(lp).contains_points(grid)
    img = inside.reshape(gx.shape)
    dist = ndimage.distance_transform_edt(img) * RASTER_MM
    skel = thin(img)
    deg = np.zeros(skel.shape, int)
    for i, j in zip(*np.nonzero(skel)):
        deg[i, j] = len(_neighbours(skel, i, j))
    nodes = {(int(i), int(j)) for i, j in zip(*np.nonzero(skel & (deg != 2)))}
    seen_edges: set[frozenset] = set()
    out = []
    for start in nodes:
        for nb in _neighbours(skel, *start):
            if frozenset((start, nb)) in seen_edges:
                continue
            path = [start, nb]
            seen_edges.add(frozenset((start, nb)))
            while path[-1] not in nodes:
                nxt = [q for q in _neighbours(skel, *path[-1]) if q != path[-2] and frozenset((path[-1], q)) not in seen_edges]
                if not nxt:
                    break
                seen_edges.add(frozenset((path[-1], nxt[0])))
                path.append(nxt[0])
            out.append(path)
    result = []
    for path in out:
        ij = np.array(path)
        xy = np.column_stack([xs[ij[:, 0]], ys[ij[:, 1]]])
        w = 2 * dist[ij[:, 0], ij[:, 1]]
        if len(xy) > 2 * SMOOTH_POINTS + 1:
            k = np.ones(2 * SMOOTH_POINTS + 1) / (2 * SMOOTH_POINTS + 1)
            inner = np.column_stack([np.convolve(xy[:, c], k, mode="valid") for c in range(2)])
            xy = np.vstack([xy[:1], inner, xy[-1:]])
            w = np.concatenate([w[:1], np.convolve(w, k, mode="valid"), w[-1:]])
        seg = np.linalg.norm(np.diff(xy, axis=0), axis=1)
        s = np.concatenate([[0.0], np.cumsum(seg)])
        if s[-1] < max(min_length, 2 * SAMPLE_MM):
            continue
        t = np.linspace(0.0, s[-1], max(3, int(s[-1] / SAMPLE_MM) + 1))
        xy = np.column_stack([np.interp(t, s, xy[:, 0]), np.interp(t, s, xy[:, 1])])
        result.append((xy, np.interp(t, s, w)))
    return result
