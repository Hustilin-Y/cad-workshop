"""Topology optimisation (roadmap 7c): voxel FEM, the density chain, the optimiser, regions, surfaces.

Fast tests use grids under 2 k elements. The whole-part runs are marked slow.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from build123d import Align, Box, Cylinder, Pos

from cadlib import regions
from cadlib.loads import loads_of
from cadlib.topology import fem
from cadlib.topology.domain import Design, build_design
from cadlib.topology.simp import Chain, Settings, optimise, safety_estimate


def _cantilever_grid(dim, length=40, b=8, h=1.0):
    shape = (int(length / h), int(b / h)) if dim == 2 else (int(length / h), int(b / h), int(b / h))
    g = fem.Grid(shape, h, np.zeros(dim))
    pts = g.node_points()
    fixed = (dim * np.flatnonzero(pts[:, 0] < 1e-9)[:, None] + np.arange(dim)).ravel()
    tip = np.flatnonzero(pts[:, 0] > length - 1e-9)
    return g, fixed, tip


# --- fem ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("dim, modes", [(2, 3), (3, 6)])
def test_element_matrix_symmetric_with_rigid_modes(dim, modes):
    k = fem.element_matrix(dim, 0.3)
    assert np.allclose(k, k.T)
    ev = np.linalg.eigvalsh(k)
    assert (np.abs(ev) < 1e-10).sum() == modes
    assert (ev > -1e-10).all()


@pytest.mark.parametrize("dim", [2, 3])
def test_voxel_cantilever_matches_timoshenko(dim):
    length, b, e, nu, force = 40.0, 8.0, 2000.0, 0.3, 10.0
    g, fixed, tip = _cantilever_grid(dim, length, b)
    s = fem.Solver(g, nu, fixed, thickness=b)
    s.update(np.full(g.n_elements, e))
    f = np.zeros(g.n_dofs)
    f[dim * tip + dim - 1] = -force / len(tip)
    u, _ = s.solve(f, rtol=1e-9)
    inertia = b**4 / 12
    kappa = 10 * (1 + nu) / (12 + 11 * nu)
    ref = force * length**3 / (3 * e * inertia) + force * length / (kappa * e / (2 * (1 + nu)) * b * b)
    got = -u[dim * tip + dim - 1].mean()
    assert got == pytest.approx(ref, rel=0.05)


def test_multigrid_cg_equals_direct_solve():
    from scipy.sparse.linalg import spsolve

    g, fixed, tip = _cantilever_grid(3, 32, 8)
    s = fem.Solver(g, 0.35, fixed)
    assert s.levels >= 1
    rng = np.random.default_rng(0)
    s.update(1e3 * (fem.E_MIN + rng.random(g.n_elements) ** 3))
    f = np.zeros(g.n_dofs)
    f[3 * tip + 2] = -1.0
    u, its = s.solve(f, rtol=1e-10, maxiter=2000)
    direct = spsolve(s.matrix.tocsc(), np.where(s.free, f, 0.0))
    assert np.abs(u - direct).max() <= 1e-6 * np.abs(direct).max()


def test_levels_and_padding():
    assert fem.levels_for((64, 32, 32)) >= 2
    assert fem.levels_for((7, 4, 4)) == 0
    assert fem.padded(13, 2) == 16


# --- the density chain ----------------------------------------------------------------------------


def _bare_design(shape, up_axis=1, up_sign=1):
    g = fem.Grid(shape, 1.0, np.zeros(len(shape)))
    n = g.n_elements
    up = np.zeros(3)
    up[up_axis] = up_sign
    return Design(g, np.ones(n, bool), np.zeros(n, bool), np.zeros(n, bool), np.array([], int), [], [None],
                  np.zeros(n, bool), up_axis, up_sign, up, spans=[(0, s) for s in shape])


@pytest.mark.parametrize("shape, axis, sign", [((8, 6), 1, 1), ((8, 6), 0, -1), ((5, 4, 6), 2, 1), ((5, 4, 6), 1, -1)])
def test_chain_sensitivities_match_finite_differences(shape, axis, sign):
    rng = np.random.default_rng(1)
    d = _bare_design(shape, axis, sign)
    d.keep[3] = True
    d.avoid[7] = True
    chain = Chain(d, 1.6, overhang=True)
    chain.beta = 4.0
    x = rng.random(d.grid.n_elements)
    w = rng.random(d.grid.n_elements)
    rho, state = chain.forward(x)
    grad = chain.backward(w, state)
    for i in rng.choice(len(x), 12, replace=False):
        xp, xm = x.copy(), x.copy()
        xp[i] += 1e-6
        xm[i] -= 1e-6
        fd = (w @ chain.forward(xp)[0] - w @ chain.forward(xm)[0]) / 2e-6
        assert grad[i] == pytest.approx(fd, rel=1e-5, abs=1e-8)


def test_am_filter_leaves_nothing_unsupported():
    """A solid block floating above the bed is not printed; a column from the bed is."""
    d = _bare_design((10, 10), up_axis=1)
    x = np.zeros((10, 10))
    x[2:4, 0:10] = 1.0               # a column standing on the bed (y = 0)
    x[7:9, 5:8] = 1.0                # a block hanging in the air
    chain = Chain(d, 1.0001, overhang=True)
    chain.beta = 64
    rho, _ = chain._am(x.ravel())
    rho = rho.reshape(10, 10)
    assert rho[2:4, :].min() > 0.95
    assert rho[7:9, 5:8].max() < 0.05


def _cantilever_design(nx=48, ny=24, overhang=False):
    g = fem.Grid((nx, ny), 1.0, np.zeros(2))
    n = g.n_elements
    pts = g.node_points()
    fixed = (2 * np.flatnonzero(pts[:, 0] < 1e-9)[:, None] + np.arange(2)).ravel()
    f = np.zeros(g.n_dofs)
    tip = np.flatnonzero((pts[:, 0] == nx) & (pts[:, 1] == ny // 2))
    f[2 * tip + 1] = -1.0
    pad = np.zeros(n, bool)
    return Design(g, np.ones(n, bool), np.zeros(n, bool), np.zeros(n, bool), fixed, [f], [None], pad, 1, 1,
                  np.array([0.0, 1.0, 0.0]), spans=[(0, nx), (0, ny)]), fixed


def test_optimiser_meets_volume_and_lowers_compliance():
    d, fixed = _cantilever_design()
    s = fem.Solver(d.grid, 0.3, fixed)
    res = optimise(d, s, 1.0, Settings(volume=0.3, radius=1.5, iterations=80, beta_every=20, overhang=False))
    assert res.rho.mean() == pytest.approx(0.3, abs=0.01)
    assert res.history[-1] < 0.5 * res.history[0]
    grey = ((res.rho > 0.1) & (res.rho < 0.9)).mean()
    assert grey < 0.05


def test_symmetry_mirrors_the_design():
    d, fixed = _cantilever_design()
    d.symmetry = (1,)
    s = fem.Solver(d.grid, 0.3, fixed)
    res = optimise(d, s, 1.0, Settings(volume=0.3, radius=1.5, iterations=30, overhang=False))
    a = res.x.reshape(d.grid.shape)
    assert np.allclose(a, a[:, ::-1], atol=1e-9)


def test_safety_estimate_scales_with_load():
    d, fixed = _cantilever_design(32, 16)
    s = fem.Solver(d.grid, 0.3, fixed)
    res = optimise(d, s, 2000.0, Settings(volume=0.4, radius=1.5, iterations=40, overhang=False))
    one, _, _ = safety_estimate(d, s, res, 2000.0, 0.3, 40.0, 30.0, 99.0)
    res.displacements = [2 * u for u in res.displacements]
    two, _, _ = safety_estimate(d, s, res, 2000.0, 0.3, 40.0, 30.0, 99.0)
    assert two == pytest.approx(one / 2, rel=1e-9)


# --- regions and the design problem ---------------------------------------------------------------


def test_regions_contain():
    pts = np.array([[0, 0, 0], [0, 2.6, 0], [0, 3.5, 0], [10, 0, 0]], float)
    bounds = (np.array([0, -5, -5]), np.array([10, 5, 5]))
    hole = regions.hole((0, 0, 0), "z", 5.5)
    assert hole.contains(pts, bounds).tolist() == [True, True, False, False]
    assert regions.face("+x").contains(pts, bounds).tolist() == [False, False, False, True]
    assert regions.box((-1, -1, -1), (1, 3, 1)).contains(pts, bounds).tolist() == [True, True, False, False]
    with pytest.raises(ValueError):
        regions.face("-x", fix="w")


def test_support_regions_parse_and_beam_estimate_steps_aside():
    from cadlib.checks import Report
    from cadlib.loads import check_loads

    declared = loads_of(SimpleNamespace(LOADS=[{"n": 10, "at": (5, 0, 5), "dir": "-z"}],
                                        SUPPORT=[regions.hole((0, 0, 5), "x", 4)]))
    assert not declared[1].is_beam
    r = Report()
    import trimesh

    assert check_loads(r, declared, trimesh.creation.box((10, 10, 10)), "PLA") == 1.0
    assert any(c.name == "Load" and "not as a beam" in c.message for c in r.checks)
    with pytest.raises(ValueError):
        loads_of(SimpleNamespace(LOADS=[{"n": 10, "at": (5, 0, 5), "dir": "-z"}],
                                 SUPPORT=[regions.face("-x"), "-x"]))


def _block_problem(planar=False):
    domain = Box(40, 20, 10, align=(Align.MIN, Align.MIN, Align.MIN))
    hole = Pos(4, 10, 5) * Cylinder(1.5, 12)
    declared = loads_of(SimpleNamespace(LOADS=[{"n": 20, "at": (38, 10, 5), "dir": "-y"}],
                                        SUPPORT=[regions.face("-x")]))
    return domain, hole, declared


@pytest.mark.parametrize("planar", [False, True])
def test_design_voxelises_domain_regions_and_loads(planar):
    domain, hole, (loads, support) = _block_problem()
    d = build_design(domain, [], [hole], loads, support, 2.0, print_down="-z", planar=planar)
    assert d.dim == (2 if planar else 3)
    assert d.inside.sum() == (20 * 10 if planar else 20 * 10 * 5)
    assert d.avoid[d.inside].sum() >= 1                       # the hole
    assert len(d.fixed) > 0
    assert abs(d.forces[0].sum() + 20.0) < 1e-9               # all of the load, along -y
    assert d.keep.any() and d.pad.any()


def test_planar_rejects_a_load_out_of_plane():
    domain, hole, _ = _block_problem()
    loads, support = loads_of(SimpleNamespace(LOADS=[{"n": 20, "at": (38, 10, 5), "dir": "-z"}],
                                              SUPPORT=[regions.face("-x")]))
    with pytest.raises(ValueError, match="planar"):
        build_design(domain, [], [], loads, support, 2.0, planar=True)


def test_load_outside_the_domain_is_an_error():
    domain, _, _ = _block_problem()
    loads, support = loads_of(SimpleNamespace(LOADS=[{"n": 20, "at": (90, 10, 5), "dir": "-y"}],
                                              SUPPORT=[regions.face("-x")]))
    with pytest.raises(ValueError, match="outside the design domain"):
        build_design(domain, [], [], loads, support, 2.0)


# --- whole runs -----------------------------------------------------------------------------------


def _profile():
    from cadlib.config import load_profile

    return load_profile()


@pytest.mark.slow
def test_planar_optimize_gives_a_solid_with_the_hole(tmp_path):
    from cadlib import topology as tp
    from cadlib.style.log import drain

    domain = Box(60, 30, 6, align=(Align.MIN, Align.MIN, Align.MIN))
    holes = [Pos(4, y, 3) * Cylinder(1.6, 10) for y in (5, 25)]
    drain()
    body = tp.optimize(domain, _profile(), [{"n": 40, "at": (58, 15, 3), "dir": "-y"}],
                       [tp.hole((4, 5, 3), "z", 3.2), tp.hole((4, 25, 3), "z", 3.2)],
                       avoid=holes, print_down="-z", planar=True, frozen=tmp_path / "t.npz")
    notes = drain()
    assert any("preliminary result" in n.message for n in notes)
    assert body.is_valid and len(body.solids()) == 1
    assert 0.03 * 60 * 30 * 6 < body.volume < 0.8 * 60 * 30 * 6
    # the screw hole stays exact: a point on its axis is empty, one just past its wall is not cut away
    assert not body.is_inside((4, 5, 3))
    # frozen: the second build reads it back
    again = tp.optimize(domain, _profile(), [{"n": 40, "at": (58, 15, 3), "dir": "-y"}],
                        [tp.hole((4, 5, 3), "z", 3.2), tp.hole((4, 25, 3), "z", 3.2)],
                        avoid=holes, print_down="-z", planar=True, frozen=tmp_path / "t.npz")
    assert any("from the frozen result" in n.message for n in drain())
    assert again.volume == pytest.approx(body.volume, rel=1e-6)


def test_frozen_only_mode_refuses_to_optimise(tmp_path, monkeypatch):
    from cadlib import topology as tp

    monkeypatch.setenv("CAD_TOPOLOGY", "frozen")
    domain = Box(30, 20, 4, align=(Align.MIN, Align.MIN, Align.MIN))
    with pytest.raises(RuntimeError, match="frozen"):
        tp.optimize(domain, _profile(), [{"n": 10, "at": (29, 10, 2), "dir": "-y"}], tp.face("-x"),
                    planar=True, frozen=tmp_path / "t.npz")


@pytest.mark.slow
def test_3d_optimize_is_watertight_and_overhang_free(tmp_path):
    from cadlib import topology as tp
    from cadlib.checks import check_mesh

    p = _profile()
    domain = Box(48, 16, 32, align=(Align.MIN, Align.MIN, Align.MIN))
    mesh = tp.optimize(domain, p, [{"n": 30, "at": (46, 8, 28), "dir": "-z"}], tp.face("-x"),
                       print_down="-y", frozen=tmp_path / "t.npz")
    assert mesh.is_watertight
    assert len(mesh.split(only_watertight=False)) == 1
    report = check_mesh(mesh, p, 1, "-y")
    assert not report.failed


def test_fix_needles_collapses_a_needle():
    """A pyramid whose base carries a vertex 1e-5 mm off the edge the side face keeps whole: the base
    triangle along that edge is a needle (zero area in a 3MF). It is collapsed, the pyramid stays."""
    import trimesh

    from cadlib.topology.surface import fix_needles

    v = np.array([[0, 0, 0], [2, 0, 0], [2, 2, 0], [0, 2, 0], [1, 1, 2], [1, 1e-5, 0]], float)
    f = np.array([[0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4],          # sides
                  [5, 1, 2], [5, 2, 3], [5, 3, 0], [0, 5, 1]])           # base, the last one the needle
    m = trimesh.Trimesh(v, f, process=False)
    m.fix_normals()
    assert m.is_watertight
    out = fix_needles(m)
    assert out.is_watertight and out.is_winding_consistent
    assert len(out.vertices) == 5 and len(out.faces) == 6
    assert out.volume == pytest.approx(8 / 3, rel=1e-4)


@pytest.mark.slow
def test_sag_limit_adds_material_for_a_light_load(tmp_path):
    """A light load sized by strength alone gives a thin, soft part; with a sag limit the volume grows
    until the sag at the load's point is within it."""
    from cadlib import topology as tp
    from cadlib.topology import _load_frozen

    domain = Box(80, 30, 6, align=(Align.MIN, Align.MIN, Align.MIN))
    loads = [{"n": 15, "at": (78, 15, 3), "dir": "-y"}]
    args = dict(print_down="-z", planar=True)
    soft = tp.optimize(domain, _profile(), loads, tp.face("-x"), max_sag=False, frozen=tmp_path / "a.npz", **args)
    stiff = tp.optimize(domain, _profile(), loads, tp.face("-x"), max_sag=0.15, frozen=tmp_path / "b.npz", **args)
    assert stiff.volume > 1.2 * soft.volume
    (meta, _), = _load_frozen(tmp_path / "b.npz").values()
    assert meta["sag"] <= meta["sag_limit"] * 1.2 or meta["limit"] == "max"
    (soft_meta, _), = _load_frozen(tmp_path / "a.npz").values()
    assert soft_meta["sag"] is None


# --- the examples' frozen results ------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent

# Every build of an example that reads its committed topology.npz: (folder, --material, --set items).
# The topology examples print in PETG (PRINT_HINTS), so their file holds the default and the PETG build.
FROZEN_BUILDS = [
    ("parts/example-topology", None, []),
    ("parts/example-topology", "petg", []),
    ("parts/example-topology-plate", None, []),
    ("parts/example-topology-plate", "petg", []),
    *(("parts/example-styles", None, [f"STYLE={s!r}", "DRIVEN=True"]) for s in ("hitech", "gaudi", "parametric", "biomech")),
]


class _Keyed(Exception):
    """Stops a build at its topology key: the optimisation and the body are not needed to compare it."""


def _frozen_key(folder, material, sets, monkeypatch) -> str:
    """The topology key a build of the example computes, the build stopped there."""
    import cadlib.topology as tp
    from cad import apply_overrides, load_model, run_model
    from cadlib.config import load_profile

    keys, real_key = [], tp._key

    def record(*a, **kw):
        keys.append(real_key(*a, **kw))
        raise _Keyed

    with monkeypatch.context() as patch:  # undone at once: the next build wraps the real key again
        patch.setattr(tp, "_key", record)
        module = load_model(ROOT / folder)
        apply_overrides(module, sets)
        with pytest.raises(_Keyed):
            run_model(module, load_profile(material=material) if material else load_profile())
    return keys[0]


def test_no_committed_frozen_result_is_left_over(monkeypatch):
    """Every result in a committed topology.npz belongs to a build in FROZEN_BUILDS. A refreeze adds the
    new key and keeps the old one, so without this check the file grows with results nothing reads."""
    import cadlib.topology as tp

    used: dict[str, set] = {}
    for folder, material, sets in FROZEN_BUILDS:
        used.setdefault(folder, set()).add(_frozen_key(folder, material, sets, monkeypatch))
    for folder, keys in used.items():
        left = set(tp._load_frozen(ROOT / folder / tp.FROZEN_FILE)) - keys
        assert not left, (f"{folder}/{tp.FROZEN_FILE} holds results no build reads: {sorted(left)}. "
                          "Drop them (tp._save_frozen with the rest) or add their build to FROZEN_BUILDS")


def test_every_committed_frozen_file_is_checked():
    committed = {f.parent.relative_to(ROOT).as_posix() for base in ("parts", "remix")
                 for f in (ROOT / base).glob("example-*/topology.npz")}
    assert committed == {folder for folder, _, _ in FROZEN_BUILDS}, "add the example's builds to FROZEN_BUILDS"


@pytest.mark.parametrize("folder,material,sets", FROZEN_BUILDS,
                         ids=lambda v: v if isinstance(v, str) else ",".join(v) if isinstance(v, list) else None)
def test_example_frozen_topology_matches_its_model(folder, material, sets, monkeypatch):
    """The key a build of the example computes (a hash of its domain, keep, avoid, loads, plastic and
    settings) is in its committed topology.npz. Otherwise the model or an input changed and the file is
    stale: CI's CAD_TOPOLOGY=frozen build fails and the server cannot build it."""
    import cadlib.topology as tp

    key = _frozen_key(folder, material, sets, monkeypatch)
    frozen = tp._load_frozen(ROOT / folder / tp.FROZEN_FILE)
    command = " ".join(["uv run cad.py build", folder, *(f"--set {s}" for s in sets),
                        *([f"--material {material}"] if material else [])])
    assert key in frozen, (f"{folder}/{tp.FROZEN_FILE} has no result for key {key} (it holds "
                               f"{sorted(frozen)}): the model or its inputs changed. Refreeze with `{command}` (add --topo "
                               "where the file held a full result) and commit the file")


def test_the_frozen_key_does_not_hash_how_a_solid_is_triangulated():
    """Windows and Linux mesh a hole's cylinder to the same vertices but join them into other triangles
    (CI 2026-12-10), so a key that hashed the triangles never matched across machines."""
    import manifold3d as mf
    import cadlib.topology as tp

    v = np.array([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0], [0, 0, 5], [10, 0, 5], [10, 10, 5], [0, 10, 5]],
                 np.float32)
    quads = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]

    def box(split):
        tris = []
        for a, b, c, d in quads:
            tris += [(a, b, c), (a, c, d)] if split else [(a, b, d), (b, c, d)]
        return mf.Manifold(mf.Mesh(vert_properties=v, tri_verts=np.array(tris, np.uint32)))

    one, other = box(True), box(False)
    assert not np.array_equal(np.asarray(one.to_mesh().tri_verts), np.asarray(other.to_mesh().tri_verts))
    assert tp._mesh_bytes(one) == tp._mesh_bytes(other)


def test_a_result_frozen_under_the_old_key_is_still_found(tmp_path, monkeypatch):
    """Owner's parts frozen before the key change are read, not run again, and move to the new key."""
    import cadlib.topology as tp

    monkeypatch.setattr(tp, "_key", lambda *a: "new")
    monkeypatch.setattr(tp, "_legacy_key", lambda *a: "old")
    path = tmp_path / tp.FROZEN_FILE
    tp._save_frozen(path, {"old": ({"quality": "full", "h": 1.0, "saved": 1}, np.zeros(3))})
    entries = tp._load_frozen(path)
    hit = tp._lookup(entries, path, {}, None, [], [])
    assert hit is not None and hit[0]["quality"] == "full"
    assert set(tp._load_frozen(path)) == {"new"}


def test_the_frozen_key_of_a_cad_solid_does_not_depend_on_its_tessellation(monkeypatch):
    """Windows and Linux tessellate a curved solid to different vertex counts (example-styles gaudi,
    2672 against 2656 vertices on CI 2026-12-10): a build123d solid is keyed by its B-rep, not a mesh."""
    from build123d import Cylinder, Pos
    import cadlib.topology as tp
    import cadlib.topology.domain as dom

    one = tp._mesh_bytes(Pos(1, 2, 3) * Cylinder(5, 10))
    assert one != tp._mesh_bytes(Pos(1, 2, 3) * Cylinder(5, 10.01))

    def no_mesh(obj):
        raise AssertionError("a CAD solid must not be tessellated for its key")

    monkeypatch.setattr(dom, "to_manifold", no_mesh)
    assert tp._mesh_bytes(Pos(1, 2, 3) * Cylinder(5, 10)) == one
