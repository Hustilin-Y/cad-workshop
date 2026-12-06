"""Per-face tessellation: triangles grouped by B-rep face (or mesh region), the face index kept in step."""

import tempfile
from pathlib import Path

import numpy
import pytest
import trimesh
from build123d import Axis, Box, Cylinder, Pos, Sphere, export_stl, fillet

from cadlib.export import ANGULAR_TOL_RAD, LINEAR_TOL_MM, export_all, shape_to_mesh
from cadlib.facemesh import FaceMesh, drop_degenerate, from_mesh, reorder, tessellate


def shape_to_mesh_via_stl(shape) -> trimesh.Trimesh:
    """The path before per-face tessellation: OCCT writes an STL, trimesh reads it back."""
    with tempfile.TemporaryDirectory() as tmp:
        stl = Path(tmp) / "shape.stl"
        export_stl(shape, stl, tolerance=LINEAR_TOL_MM, angular_tolerance=ANGULAR_TOL_RAD)
        return trimesh.load(stl, force="mesh")


def with_one_zero_area_triangle(fm: FaceMesh) -> FaceMesh:
    """fm with a zero-area triangle inserted in the middle, owned by the face of its neighbours."""
    at = len(fm.face) // 2
    a, b, _ = fm.mesh.faces[at]
    faces = numpy.insert(fm.mesh.faces, at, [a, a, b], axis=0)
    face = numpy.insert(fm.face, at, fm.face[at])
    return FaceMesh(trimesh.Trimesh(fm.mesh.vertices, faces, process=False), face)


def test_box_with_hole_faces_are_grouped(tmp_path):
    shape = Box(20, 20, 10) - Cylinder(3, 10)
    fm = tessellate(shape)
    assert fm.mesh.is_watertight
    assert len(fm.face) == len(fm.mesh.faces)
    assert (numpy.diff(fm.face) >= 0).all()
    assert set(fm.face.tolist()) == set(range(len(shape.faces())))


def test_volume_matches_the_stl_path():
    shape = Box(20, 20, 10) - Cylinder(3, 10)
    old = shape_to_mesh_via_stl(shape)
    assert tessellate(shape).mesh.volume == pytest.approx(old.volume, rel=0.005)


def test_drop_degenerate_keeps_face_in_step():
    fm = tessellate(Box(10, 10, 10))
    broken = with_one_zero_area_triangle(fm)
    kept = drop_degenerate(broken)
    assert len(kept.face) == len(kept.mesh.faces) == len(fm.mesh.faces)
    numpy.testing.assert_array_equal(kept.face, fm.face)
    numpy.testing.assert_array_equal(kept.mesh.faces, fm.mesh.faces)


def test_regions_of_a_mesh_cube_are_six():
    fm = from_mesh(trimesh.creation.box((10, 10, 10)))
    assert len(set(fm.face.tolist())) == 6
    assert (numpy.diff(fm.face) >= 0).all()


def test_sphere_poles_dropped_and_closed():
    """A sphere's poles come out as zero-area triangles: dropped, the rest closed, the face index in step."""
    fm = drop_degenerate(tessellate(Pos(0, 0, 20) * Sphere(20)))
    assert fm.mesh.is_watertight
    assert len(fm.face) == len(fm.mesh.faces)


def test_reversed_faces_point_outwards():
    """A hole's faces are reversed in the B-rep: their triangles are flipped, so the volume is positive."""
    fm = tessellate(Box(20, 20, 10) - Cylinder(3, 10))
    assert fm.mesh.is_winding_consistent
    assert fm.mesh.volume > 0


def test_reorder_moves_face_with_the_triangles():
    fm = tessellate(Box(10, 10, 10))
    order = numpy.arange(len(fm.face))[::-1]
    back = reorder(fm, order)
    numpy.testing.assert_array_equal(back.face, fm.face[::-1])
    numpy.testing.assert_array_equal(back.mesh.faces, fm.mesh.faces[::-1])
    with pytest.raises(ValueError):
        reorder(fm, numpy.zeros(len(fm.face), dtype=int))


def test_export_all_writes_stl_and_3mf_from_the_face_mesh(tmp_path):
    files = export_all(Pos(0, 0, 5) * Box(20, 20, 10) - Pos(0, 0, 5) * Cylinder(3, 10), tmp_path, "part")
    fm = files.face_mesh
    assert len(fm.face) == len(fm.mesh.faces)
    for fmt in ("stl", "3mf"):
        mesh = trimesh.load(files[fmt], force="mesh")
        assert len(mesh.faces) == len(fm.mesh.faces), fmt
        assert mesh.volume == pytest.approx(fm.mesh.volume, rel=1e-4), fmt


def test_located_shape_lands_where_it_is_placed():
    """A moved and turned shape: the face's location is applied to its nodes."""
    from build123d import Rot

    shape = Pos(30, -10, 5) * Rot(0, 0, 30) * Box(20, 10, 4)
    fm = tessellate(shape)
    bb = shape.bounding_box()
    numpy.testing.assert_allclose(fm.mesh.bounds, [tuple(bb.min), tuple(bb.max)], atol=1e-6)
    assert fm.mesh.volume == pytest.approx(800)


def _filleted_box():
    box = Box(20, 16, 10)
    return fillet(box.edges().filter_by(Axis.Z), 3)


@pytest.mark.parametrize("make", [lambda: Box(20, 16, 10), _filleted_box, lambda: Cylinder(6, 12)],
                         ids=["box", "filleted-box", "cylinder"])
def test_exported_mesh_is_watertight(tmp_path, make):
    """Per-face pieces share their edge vertices once merged: the mesh STL and 3MF are written from is closed."""
    fm = export_all(make(), tmp_path, "part", ("stl", "3mf")).face_mesh
    assert fm.mesh.is_watertight and fm.mesh.is_winding_consistent
    assert len(fm.face) == len(fm.mesh.faces)


def test_tessellate_matches_the_stl_path_triangle_for_triangle():
    """Relative deflection, as export_stl meshes: the same triangle count as before per-face tessellation."""
    for make in (_filleted_box, lambda: Pos(0, 0, 20) * Sphere(20), lambda: Box(20, 20, 10) - Cylinder(3, 10)):
        old = shape_to_mesh_via_stl(make())  # a fresh shape each: OCCT keeps a triangulation on the shape
        assert len(tessellate(make()).mesh.faces) == len(old.faces)


def test_shape_to_mesh_is_the_stl_round_trip():
    """Topology's frozen results and the FEA cache hash this mesh: it stays exactly the STL round trip,
    also after the same shape went through the per-face path."""
    shape = _filleted_box()
    with tempfile.TemporaryDirectory() as tmp:
        stl = Path(tmp) / "shape.stl"
        export_stl(_filleted_box(), stl, tolerance=LINEAR_TOL_MM, angular_tolerance=ANGULAR_TOL_RAD)
        old = trimesh.load(stl, force="mesh", process=True)
    old.update_faces(old.nondegenerate_faces())
    old.remove_unreferenced_vertices()
    tessellate(shape)
    mesh = shape_to_mesh(shape)
    assert (len(mesh.vertices), len(mesh.faces)) == (len(old.vertices), len(old.faces))
    numpy.testing.assert_array_equal(mesh.vertices, old.vertices)
    numpy.testing.assert_array_equal(mesh.faces, old.faces)
