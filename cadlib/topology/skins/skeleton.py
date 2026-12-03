"""The optimised outline reduced to a few key points (roadmap 7e): where its members end, meet and bend.

The skins of 7d laid their trusses on a fine grid inside the thin optimised outline, which gave a
busy tangle of short bars. A tidy frame needs few nodes: the outline is thinned to its centrelines
(`axis.branches`), each centreline is simplified to its real bends (Ramer-Douglas-Peucker with a
tolerance of a share of the member width), and points closer than `merge` mm are merged, so the
small triangles the density filter leaves in a corner collapse into one joint. The least-volume
truss then picks and sizes the bars between these points (`hitech.solve`).
"""

from __future__ import annotations

import numpy as np

BEND_SHARE = 0.6            # a bend is kept when the centreline leaves the chord by this share of the merge distance


def _rdp(pts: np.ndarray, tol: float) -> list[int]:
    """Indices of the Ramer-Douglas-Peucker simplification of a polyline."""
    if len(pts) < 3:
        return list(range(len(pts)))
    a, b = pts[0], pts[-1]
    ab = b - a
    length = float(np.linalg.norm(ab))
    if length < 1e-9:
        d = np.linalg.norm(pts - a, axis=1)
    else:
        rel = pts - a
        d = np.abs(ab[0] * rel[:, 1] - ab[1] * rel[:, 0]) / length
    k = int(np.argmax(d))
    if d[k] <= tol:
        return [0, len(pts) - 1]
    left = _rdp(pts[: k + 1], tol)
    right = _rdp(pts[k:], tol)
    return left[:-1] + [i + k for i in right]


def key_points(loops: list[np.ndarray], merge: float) -> np.ndarray:
    """(k, 2) points: the ends, junctions and bends of the outline's centrelines, none closer than
    `merge` (closer ones are replaced by their mean)."""
    from .axis import branches

    pts = []
    for centre, _ in branches(loops, min_length=0.0):
        keep = _rdp(centre, BEND_SHARE * merge)
        pts.extend(centre[keep])
    if not pts:
        return np.zeros((0, 2))
    return merge_points(np.asarray(pts, float), merge)


def merge_points(pts: np.ndarray, merge: float) -> np.ndarray:
    """Points closer than `merge` replaced by their mean, repeated until none are."""
    from scipy.cluster.hierarchy import fcluster, linkage

    pts = np.asarray(pts, float)
    if len(pts) < 2:
        return pts
    labels = fcluster(linkage(pts, method="complete"), t=merge, criterion="distance")
    return np.array([pts[labels == k].mean(axis=0) for k in np.unique(labels)])
