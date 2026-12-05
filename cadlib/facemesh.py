"""A triangle mesh that remembers which B-rep face (or, for a mesh part, which region) each triangle came from.

`tessellate` meshes a build123d shape face by face, so the triangles of one face stay together and carry
that face's index in `shape.faces()`. `from_mesh` does the same for a finished mesh by splitting it into
regions of nearly flat neighbours. The face roles (bed, mating, cosmetic, ...) are assigned per face later
and travel with the triangles through `drop_degenerate` and `reorder`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import trimesh
from build123d import Shape
from OCP.BRep import BRep_Tool
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.TopAbs import TopAbs_REVERSED
from OCP.TopLoc import TopLoc_Location

from .export import ANGULAR_TOL_RAD, LINEAR_TOL_MM


@dataclass(frozen=True)
class FaceMesh:
    """`face[i]` is the B-rep face index (or region index) of triangle `mesh.faces[i]`."""

    mesh: trimesh.Trimesh
    face: np.ndarray  # int32, one entry per triangle


def tessellate(shape: Shape, linear_tol: float = LINEAR_TOL_MM, angular_tol: float = ANGULAR_TOL_RAD) -> FaceMesh:
    """Mesh the shape once, then collect the triangles face by face in `shape.faces()` order.

    One mesh call for the whole shape makes neighbouring faces share their edge points, so the merged mesh
    is closed. A face OCCT could not triangulate is left out (its index never appears in `face`).

    The deflection is relative (to each edge's size), as build123d's `export_stl` has always meshed our parts:
    the same triangles as before, and an absolute 0.02 mm would nearly double threads at a slower build.
    """
    BRepMesh_IncrementalMesh(shape.wrapped, linear_tol, True, angular_tol, True)
    vertices, triangles, owners = [], [], []
    offset = 0
    for index, face in enumerate(shape.faces()):
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face.wrapped, loc)
        if tri is None or tri.NbTriangles() == 0:
            continue
        # One OCP call per node and per triangle is the cost here: the location is applied in numpy instead.
        nodes = np.array([p.Coord() for p in map(tri.Node, range(1, tri.NbNodes() + 1))])
        if not loc.IsIdentity():
            trsf = loc.Transformation()
            m = np.array([[trsf.Value(r, c) for c in range(1, 5)] for r in range(1, 4)])
            nodes = nodes @ m[:, :3].T + m[:, 3]
        corners = np.array([corner.Get() for corner in map(tri.Triangle, range(1, tri.NbTriangles() + 1))], dtype=np.int64) - 1
        if face.wrapped.Orientation() == TopAbs_REVERSED:
            corners = corners[:, ::-1]
        vertices.append(nodes)
        triangles.append(corners + offset)
        owners.append(np.full(len(corners), index, dtype=np.int32))
        offset += len(nodes)
    if not triangles:
        raise ValueError("the shape has no triangulated faces")
    mesh = trimesh.Trimesh(np.concatenate(vertices), np.concatenate(triangles), process=False)
    mesh.merge_vertices()  # remaps vertex indices only, the triangle order stays
    return FaceMesh(mesh, np.concatenate(owners))


def from_mesh(mesh: trimesh.Trimesh, angle_deg: float = 20.0) -> FaceMesh:
    """Regions of a finished mesh: triangles joined across edges whose normals differ by less than angle_deg.

    The triangles are reordered so each region is one contiguous run, regions numbered by their first triangle.
    The mesh should have its vertices merged (otherwise no triangle has a neighbour).
    """
    joined = mesh.face_adjacency[mesh.face_adjacency_angles < math.radians(angle_deg)]
    region = trimesh.graph.connected_component_labels(joined, node_count=len(mesh.faces)).astype(np.int32)
    return reorder(FaceMesh(mesh, region), np.argsort(region, kind="stable"))


def drop_degenerate(fm: FaceMesh) -> FaceMesh:
    """OCCT tessellates sphere poles and roundings with zero-area triangles: drop them and their `face` entries.

    Otherwise the mesh looks open and falls apart into "bodies". Returns `fm` itself when nothing is dropped.
    """
    keep = fm.mesh.nondegenerate_faces()
    if keep.all():
        return fm
    mesh = trimesh.Trimesh(fm.mesh.vertices, fm.mesh.faces[keep], process=False)
    mesh.remove_unreferenced_vertices()
    return FaceMesh(mesh, fm.face[keep])


def reorder(fm: FaceMesh, order: np.ndarray) -> FaceMesh:
    """The same triangles in a new order: triangle i of the result is triangle order[i] of `fm`."""
    order = np.asarray(order)
    if len(order) != len(fm.face) or not np.array_equal(np.sort(order), np.arange(len(fm.face))):
        raise ValueError("order must be a permutation of the triangles")
    return FaceMesh(trimesh.Trimesh(fm.mesh.vertices, fm.mesh.faces[order], process=False), fm.face[order])
