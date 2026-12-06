"""Face roles: helper marks by signature, model overrides by position, auto bed / hidden / cosmetic."""

import math
import time
import tracemalloc

import numpy
import pytest
import trimesh
from build123d import Axis, Box, Cylinder, Pos, Rot

from cadlib import roles, threads
from cadlib.facemesh import from_mesh, tessellate


def a_plate_with_400_holes():
    """A 200 x 200 x 3 mm plate with a 20 x 20 grid of Ø2 through holes: about 400 B-rep faces."""
    holes = [Pos(-95 + 10 * i, -95 + 10 * j, 0) * Cylinder(1, 3) for i in range(20) for j in range(20)]
    return Box(200, 200, 3) - holes


def a_hollow_box(subdivisions: int) -> trimesh.Trimesh:
    """A 40 mm cube with a sealed spherical cavity R15 inside (the sphere's triangles face inwards)."""
    ball = trimesh.creation.icosphere(subdivisions=subdivisions, radius=15)
    ball.invert()
    return trimesh.util.concatenate([trimesh.creation.box(extents=(40, 40, 40)), ball])


def random_rays(count: int, spread: float, seed: int = 1) -> tuple[numpy.ndarray, numpy.ndarray]:
    rng = numpy.random.default_rng(seed)
    dirs = rng.normal(size=(count, 3))
    return rng.uniform(-spread, spread, (count, 3)), dirs / numpy.linalg.norm(dirs, axis=1)[:, None]


def test_bed_cosmetic_and_helper_hole():
    hole = roles.mark_tool(Cylinder(1.7, 10), "mating", "free", source="test")
    part = Box(20, 20, 10) - Pos(5, 0, 0) * hole      # moved after marking
    fm = tessellate(part)
    rm = roles.classify(part, fm, roles.drain(), down=(0, 0, -1))
    by_role = rm.areas()
    assert by_role["bed"] == pytest.approx(20 * 20 - math.pi * 1.7**2, rel=0.01)
    assert by_role["mating"] == pytest.approx(2 * math.pi * 1.7 * 10, rel=0.02)
    assert "hidden" not in by_role


def test_closed_pocket_is_hidden():
    part = Box(20, 20, 20) - Box(6, 6, 6)            # sealed cavity in the middle
    rm = roles.classify(part, tessellate(part), [], down=(0, 0, -1))
    assert rm.areas()["hidden"] == pytest.approx(6 * 6 * 6, rel=0.01)


def test_override_beats_helper_and_auto():
    part = Box(20, 20, 10)
    roles.mark(part.faces().sort_by(Axis.Y)[-1], "seam")
    rm = roles.classify(part, tessellate(part), roles.drain(), down=(0, 0, -1))
    assert rm.areas()["seam"] == pytest.approx(20 * 10, rel=0.01)


def test_same_signature_two_fits_takes_the_stricter():
    a = roles.mark_tool(Cylinder(2, 5), "mating", "free", source="a")
    b = roles.mark_tool(Cylinder(2, 5), "mating", "press", source="b")
    part = Box(20, 20, 5) - Pos(-5, 0, 0) * a - Pos(5, 0, 0) * b
    rm = roles.classify(part, tessellate(part), roles.drain(), down=(0, 0, -1))
    assert {f.fit for f in rm.faces if f.role == "mating"} == {"press"}
    assert any("press" in n for n in rm.notes)


def test_turned_part_bed_follows_down():
    part = Box(20, 10, 5)
    rm = roles.classify(part, tessellate(part), [], down=(1, 0, 0))
    assert rm.areas()["bed"] == pytest.approx(10 * 5, rel=0.01)


def test_mesh_part_regions_get_auto_roles():
    fm = from_mesh(trimesh.creation.box((10, 10, 10)))
    rm = roles.classify(None, fm, [], down=(0, 0, -1))
    assert rm.areas()["bed"] == pytest.approx(100, rel=0.01)
    assert rm.areas()["cosmetic"] == pytest.approx(500, rel=0.01)


def test_mesh_part_override_by_position():
    fm = from_mesh(trimesh.creation.box((10, 10, 10)))
    roles.mark(Box(10, 10, 10).faces().sort_by(Axis.X)[-1], "seam")
    rm = roles.classify(None, fm, roles.drain(), down=(0, 0, -1))
    assert rm.areas()["seam"] == pytest.approx(100, rel=0.01)
    assert rm.areas()["cosmetic"] == pytest.approx(400, rel=0.01)


def test_many_faces_within_budget(within_budget):
    part = a_plate_with_400_holes()                  # helper in the test file
    fm = tessellate(part)                            # 203k triangles, ~7-8 s: Task 1's cost, outside the budget
    t = time.perf_counter(); roles.classify(part, fm, [], down=(0, 0, -1))
    within_budget(time.perf_counter() - t, 10.0)


def test_hidden_rays_agree_with_trimesh(monkeypatch):
    mesh = a_hollow_box(3)
    origins, dirs = random_rays(2000, 30)            # inside the cavity, in the wall, outside the cube
    expected = mesh.ray.intersects_any(origins, dirs)
    assert 0 < expected.sum() < len(expected)
    assert (roles._blocked(mesh, origins, dirs) == expected).all()
    monkeypatch.setattr(roles, "RAY_PAIR_BATCH", 7)    # tiny batches: rays split, single rays over the batch
    monkeypatch.setattr(roles, "RAY_PROBE_RAYS", 1)
    assert (roles._blocked(mesh, origins, dirs) == expected).all()


def test_hidden_rays_memory_is_bounded():
    mesh = a_hollow_box(6)                           # 82k triangles
    origins, dirs = random_rays(4800, 5)             # all from inside the cavity: each crosses it
    mesh.triangles_tree, mesh.triangles              # built once per mesh, not part of the ray pass
    tracemalloc.start()
    try:
        hit = roles._blocked(mesh, origins, dirs)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert hit.all()
    assert peak < 150e6, f"peak {peak / 1e6:.0f} MB"   # unbatched: ~300 MB here, linear in rays x triangles


def test_boss_mark_matches_convex_faces_only():
    pin = roles.mark_tool(Cylinder(2, 6), "mating", "slide", boss=True, source="pin")
    part = Box(20, 20, 4) + Pos(0, 0, 5) * pin - Pos(6, 6, 0) * Cylinder(2, 4)   # a Ø4 pin and a Ø4 hole
    rm = roles.classify(part, tessellate(part), roles.drain(), down=(0, 0, -1))
    assert rm.areas()["mating"] == pytest.approx(2 * math.pi * 2 * 6, rel=0.02)   # the pin's side above the plate
    assert {f.reason for f in rm.faces if f.role == "mating"} == {"helper:pin"}


def test_thread_faces_match_after_moving_and_turning():
    rod = roles.mark_tool(threads.external_thread_rod(8, 1.25, 10), "thread", boss=True, source="threads.external_thread_rod")
    part = Pos(3, -2, 1) * Rot(90, 0, 0) * rod
    rm = roles.classify(part, tessellate(part), roles.drain(), down=(0, 0, -1))
    areas = rm.areas()
    ends = 2 * math.pi * 4**2
    assert set(areas) == {"thread", "cosmetic"}
    assert sum(areas.values()) - areas["thread"] < 1.1 * ends     # only the two end faces are not thread


def test_helical_only_skips_the_round_faces():
    tube = threads.internal_thread_tube(16, 10, 1.5, 10)
    roles.mark_tool(tube, "thread", source="all")
    assert {m.signature.kind for m in roles.drain()} == {"cylinder", "thread"}
    assert roles.mark_tool(tube, "thread", source="only", helical_only=True) is tube
    assert [m.signature.kind for m in roles.drain()] == ["thread"]
    with pytest.raises(ValueError, match="thread"):
        roles.mark_tool(tube, "mating", "free", source="x", helical_only=True)


def test_later_override_wins_and_unmatched_override_is_noted():
    part = Box(20, 20, 10)
    top = part.faces().sort_by(Axis.Z)[-1]
    roles.mark(top, "hidden")
    roles.mark(part, "cosmetic")                      # a solid: every face on its boundary
    roles.mark(Pos(100, 0, 0) * Box(1, 1, 1), "seam")  # nowhere near the part
    rm = roles.classify(part, tessellate(part), roles.drain(), down=(0, 0, -1))
    assert set(rm.areas()) == {"cosmetic"}
    assert {f.reason for f in rm.faces} == {"override"}
    assert any("seam" in n and "no face" in n for n in rm.notes)


def test_marks_are_validated_and_drained():
    with pytest.raises(ValueError):
        roles.mark_tool(Cylinder(1, 1), "glossy", source="x")
    with pytest.raises(ValueError):
        roles.mark_tool(Cylinder(1, 1), "mating", "loose", source="x")
    tool = Cylinder(1, 1)
    assert roles.mark_tool(tool, "mating", "free", source="x") is tool
    assert [m.source for m in roles.drain()] == ["x"]       # one mark per distinct signature
    assert roles.drain() == []


def test_first_probe_block_is_bounded_on_a_big_mesh(monkeypatch):
    """The first block of rays of each round goes to the r-tree before any count is known: on a mesh
    of more triangles than RAY_PAIR_BATCH it is a single ray, so its candidates stay within one ray's
    worth (64 rays x 300k triangles were ~150 MB of ids)."""
    mesh = a_hollow_box(3)
    origins, dirs = random_rays(200, 5)
    expected = roles._blocked(mesh, origins, dirs)
    monkeypatch.setattr(roles, "RAY_PAIR_BATCH", len(mesh.faces) // 2)    # fewer pairs than triangles
    tree = mesh.triangles_tree
    blocks = []
    real = tree.intersection_v

    def recorded(lo, hi):
        blocks.append(len(lo))
        return real(lo, hi)

    monkeypatch.setattr(tree, "intersection_v", recorded)
    assert (roles._blocked(mesh, origins, dirs) == expected).all()
    assert blocks[0] == 1


def test_hidden_samples_go_in_bounded_batches(monkeypatch):
    part = Box(20, 20, 20) - Box(6, 6, 6) - Pos(5, 5, 0) * Cylinder(1, 20)   # a sealed pocket and a hole
    fm = tessellate(part)
    whole = roles.classify(part, fm, [], down=(0, 0, -1))
    sizes = []
    real = roles._blocked

    def recorded(mesh, origins, dirs):
        sizes.append(len(origins))
        return real(mesh, origins, dirs)

    monkeypatch.setattr(roles, "HIDDEN_SAMPLE_BATCH", 4)
    monkeypatch.setattr(roles, "_blocked", recorded)
    batched = roles.classify(part, fm, [], down=(0, 0, -1))
    assert max(sizes) <= 4 * roles.HIDDEN_RAYS and len(sizes) > 1
    assert batched.faces == whole.faces
    assert whole.areas()["hidden"] >= 0.99 * 6 * 6 * 6       # the pocket (and the narrow hole's wall)


def test_over_cap_names_triangles_then_faces(monkeypatch):
    monkeypatch.setattr(roles, "ROLE_MAX_TRIANGLES", 100)
    monkeypatch.setattr(roles, "ROLE_MAX_FACES", 10)
    assert roles.over_cap(100, 10) is None
    assert roles.over_cap(101, 11) == "101 triangles, over the cap of 100"
    assert roles.over_cap(50, 11, "regions") == "11 regions, over the cap of 10"
    assert roles.over_cap(50) is None


def test_thread_strips_take_the_thread_role():
    """The cylinders between a thread's turns (root and crest) are thread, as the rules treat them:
    before, they came out cosmetic or hidden in the role map (rod-cap: 14 strips, ~800 mm²)."""
    tube = threads.internal_thread_tube(16, 10, 1.5, 10)
    roles.mark_tool(tube, "thread", source="threads.internal_thread_tube", helical_only=True)
    part = tube
    rm = roles.classify(part, tessellate(part), roles.drain(), down=(0, 0, -1))
    strips = [(face, r) for face, r in zip(part.faces(), rm.faces)
              if face.geom_type.name == "CYLINDER" and face.radius < 8 - 0.1]
    assert strips and all(r.role == "thread" and r.reason == "helper:threads.internal_thread_tube" for _, r in strips)
    wall = [r for face, r in zip(part.faces(), rm.faces) if face.geom_type.name == "CYLINDER" and face.radius > 8 - 0.1]
    assert wall and all(r.role == "cosmetic" for r in wall)
