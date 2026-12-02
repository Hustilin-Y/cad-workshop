"""Planar mode in any plane: the problem is turned into the optimiser's frame (the slab in X-Y, its
thickness along Z), solved there, and the result turned back.

`plane="yz"`: the elevation lies in Y-Z and the thickness runs along X (the optimiser's x, y, z are the
model's y, z, x). `plane="xz"`: the elevation in X-Z, the thickness along Y (x, y, z are x, z, -y). Both
are rotations, so shapes, meshes, points, directions, sides and region supports turn the same way.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np

PLANES = ("xy", "yz", "xz")
AXES = "xyz"


def matrix(plane: str) -> np.ndarray:
    """P with optimiser = P @ model."""
    if plane not in PLANES:
        raise ValueError(f"plane {plane!r}: one of {', '.join(PLANES)}")
    if plane == "xy":
        return np.eye(3)
    if plane == "yz":
        return np.array([[0.0, 1, 0], [0, 0, 1], [1, 0, 0]])
    return np.array([[1.0, 0, 0], [0, 0, 1], [0, -1, 0]])


def _b3d_plane(plane: str):
    from build123d import Plane

    pm = matrix(plane)
    return Plane(origin=(0, 0, 0), x_dir=tuple(pm[0]), z_dir=tuple(pm[2]))


def shape_to(obj, plane: str):
    """A build123d shape, trimesh mesh or Manifold in the optimiser's frame."""
    return _turn(obj, plane, inverse=False)


def shape_from(obj, plane: str):
    """Back from the optimiser's frame to the model's."""
    return _turn(obj, plane, inverse=True)


def _turn(obj, plane: str, inverse: bool):
    if plane == "xy":
        return obj
    import manifold3d as mf
    import trimesh
    from build123d import Shape

    pm = matrix(plane)
    m = pm.T if inverse else pm
    if isinstance(obj, Shape):
        pl = _b3d_plane(plane)
        return pl.from_local_coords(obj) if inverse else pl.to_local_coords(obj)
    if isinstance(obj, trimesh.Trimesh):
        t = np.eye(4)
        t[:3, :3] = m
        out = obj.copy()
        out.apply_transform(t)
        return out
    if isinstance(obj, mf.Manifold):
        return obj.transform(np.hstack([m, np.zeros((3, 1))]).tolist())
    raise TypeError(f"cannot turn {type(obj).__name__} into the planar frame")


def vec_to(v, plane: str) -> tuple[float, float, float]:
    return tuple(float(c) for c in matrix(plane) @ np.asarray(v, float))


def side_to(side: str, plane: str) -> str:
    """A side like "-x" in the optimiser's frame."""
    from ..checks import down_vector

    v = matrix(plane) @ down_vector(side)
    i = int(np.argmax(np.abs(v)))
    return ("+" if v[i] > 0 else "-") + AXES[i]


def axes_to(letters: str, plane: str) -> str:
    """Axis letters (a symmetry, a `fix`) in the optimiser's frame, in x, y, z order."""
    pm = matrix(plane)
    out = {AXES[int(np.argmax(np.abs(pm[:, AXES.index(c)])))] for c in letters.lower()}
    return "".join(a for a in AXES if a in out)


def loads_to(loads, plane: str):
    """LOADS dicts with "at" and "dir" turned."""
    from ..checks import down_vector

    out = []
    for raw in loads:
        r = dict(raw)
        if "at" in r:
            r["at"] = vec_to(r["at"], plane)
        if "dir" in r:
            r["dir"] = vec_to(down_vector(r["dir"]), plane)
        out.append(r)
    return out


def support_to(support, plane: str):
    """SUPPORT (sides, or cadlib.regions) turned."""
    from ..regions import Box, Face, Hole, Region

    if isinstance(support, str):
        return side_to(support, plane)
    if isinstance(support, Region):
        support = [support]
    out = []
    for r in support:
        if isinstance(r, str):
            out.append(side_to(r, plane))
            continue
        fix = tuple(sorted(AXES.index(c) for c in axes_to("".join(AXES[i] for i in r.fix), plane)))
        if isinstance(r, Hole):
            out.append(replace(r, fix=fix, centre=vec_to(r.centre, plane), axis=vec_to(r.axis, plane)))
        elif isinstance(r, Face):
            out.append(replace(r, fix=fix, side=side_to(r.side, plane)))
        elif isinstance(r, Box):
            a, b = np.array(vec_to(r.lo, plane)), np.array(vec_to(r.hi, plane))
            out.append(replace(r, fix=fix, lo=tuple(np.minimum(a, b)), hi=tuple(np.maximum(a, b))))
        else:
            raise TypeError(f"cannot turn {type(r).__name__} into the planar frame")
    return out if isinstance(support, (list, tuple)) and not isinstance(support, str) else out[0]
