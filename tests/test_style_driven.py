"""Load-driven gaudi and hitech brackets: the layout from cadlib.structure drawn by the archetype."""

import math
from dataclasses import replace

import numpy as np
import pytest
from build123d import Vector

from cadlib.config import load_profile
from cadlib.style.archetypes import CantileverSpec, cantilever, cantilever_for_load
from cadlib.structure import layout as lay
from style_checks import assert_printable

P = load_profile(material="PETG")
SPEC = CantileverSpec(reach=120, height=90, depth=20, root_t=10, plate_t=6, load_n=30)
MAT = lay.Material(51 / 3, 51 / 3, 2550 / 3, 1.27, 0.8, 20)


def test_a_load_with_room_above_and_below_gets_the_two_bar_truss():
    # Michell: a load R from the wall with the wall reaching R above and below takes two bars at ±45°
    bars = lay.bracket("truss", reach=50, height=200, foot=0, tip=(50.0, 100.0), load_n=20, mat=MAT)
    big = [b for b in bars if abs(b.force) > 0.01 * max(abs(x.force) for x in bars)]
    assert len(big) == 2
    # within a grid step: the joint cost charges a 45° bar once per grid piece, so a gcd-1 neighbour wins
    ends = sorted(min(b.centre, key=lambda c: c[0])[1] for b in big)
    assert ends == pytest.approx([50.0, 150.0], abs=50 / 12 + 1e-6)
    assert sorted(b.force for b in big) == pytest.approx([-20 * math.sqrt(0.5), 20 * math.sqrt(0.5)], rel=0.1)


def test_a_load_at_the_top_corner_gets_a_fan_lighter_than_two_bars():
    # with no room above the optimum is a Michell fan, not the 2-bar's 2√2 P R / σ
    bars = lay.bracket("truss", reach=50, height=100, foot=0, tip=(50.0, 100.0), load_n=1, mat=MAT)
    volume = sum(abs(b.force) / (MAT.sigma_t) * math.dist(b.centre[0], b.centre[-1]) for b in bars)
    assert volume < 2 * math.sqrt(2) * 50 / MAT.sigma_t
    assert any(b.force > 0 and all(abs(z - 100) < 1e-6 for _, z in b.centre) for b in bars) or         any(b.force > 0 and max(z for _, z in b.centre) > 99 for b in bars)          # a tie from the top


@pytest.mark.parametrize("style", ["hitech", "gaudi"])
def test_driven_bracket_builds_and_prints(style):
    a = cantilever(style, replace(SPEC, driven=True), P)
    assert a.solid.is_valid and len(a.solid.solids()) == 1
    from cadlib.export import shape_to_mesh

    assert_printable(shape_to_mesh(a.solid), "-y", P)


def test_gaudi_strut_follows_the_line_of_thrust():
    a = cantilever("gaudi", replace(SPEC, driven=True), P)
    g = __import__("cadlib.style.archetypes.cantilever", fromlist=["_frame"])
    frame = g._frame(replace(SPEC, driven=True), P, g.get_dialect("gaudi"), "-y")
    (bar,) = lay.bracket("arch", reach=SPEC.reach, height=SPEC.height, foot=g._layout_material(frame).min_width,
                         tip=frame.tip_at, load_n=SPEC.load_n, mat=g._layout_material(frame))
    xs = np.array([c[0] for c in bar.centre])
    zs = np.array([c[1] for c in bar.centre])
    from cadlib.structure.funicular import thrust_line

    straight = thrust_line(xs, [], bar.centre[0], bar.centre[-1], 1.0)
    assert np.abs(zs - straight).max() < 0.5                       # a tip load: the strut stays straight
    for x, z in bar.centre[2:-3]:
        assert a.solid.is_inside(Vector(x, 0, z))                  # and the part is there


def test_other_styles_are_not_load_driven():
    with pytest.raises(ValueError, match="gaudi and hitech"):
        cantilever("gothic", replace(SPEC, driven=True), P)
    with pytest.raises(ValueError, match="not gothic"):
        cantilever_for_load("gothic", SPEC, P)          # parametric and biomech are, by their lattice (7b)


def test_a_weak_bracket_thickens_the_arm(monkeypatch):
    import importlib

    from cadlib.style.log import drain

    cl = importlib.import_module("cadlib.style.archetypes.cantilever")
    seen = iter([1.5, 3.5, 3.5])
    monkeypatch.setattr(cl, "_tip_safety", lambda *a: next(seen))
    drain()
    a = cantilever_for_load("hitech", SPEC, P)
    assert a.tunables["root_t"].value == pytest.approx(SPEC.root_t * math.sqrt(3 / 1.5) * 1.05)
    notes = " ".join(n.message for n in drain())
    assert "root_t 10.0 → 14.8" in notes and "safety ×3.5" in notes


@pytest.mark.parametrize("load", [5, 150, 400])
def test_driven_hitech_builds_from_light_to_heavy(load):
    a = cantilever("hitech", replace(SPEC, driven=True, load_n=load), P)
    assert a.solid.is_valid and len(a.solid.solids()) == 1


@pytest.mark.parametrize("style", ["hitech", "gaudi"])
def test_a_load_too_big_for_the_bracket_is_refused(style):
    with pytest.raises(ValueError, match="wider than the 10 mm arm"):
        cantilever(style, replace(SPEC, driven=True, load_n=1500 if style == "hitech" else 3000), P)


def test_a_light_load_keeps_the_arm():
    a = cantilever_for_load("gaudi", replace(SPEC, load_n=5), P)
    assert a.tunables["root_t"].value == SPEC.root_t


@pytest.mark.slow
@pytest.mark.skipif(not __import__("cadlib.fea", fromlist=["available"]).available(), reason="no fea group")
def test_the_driven_hitech_bracket_passes_the_fea(tmp_path):
    from types import SimpleNamespace

    from cadlib import fea
    from cadlib.checks import Report
    from cadlib.config import PRINTER_TOML
    from cadlib.export import shape_to_mesh
    from cadlib.loads import loads_of

    toml = tmp_path / "printer.toml"
    toml.write_text(PRINTER_TOML.read_text(encoding="utf-8").replace("edge_fac = [0.07, 0.05]",
                                                                    "edge_fac = [0.12, 0.10]")
                    .replace("envelope = 0.001", "envelope = 0.006"), encoding="utf-8")
    a = cantilever_for_load("hitech", SPEC, P)
    (load,) = a.loads
    declared = loads_of(SimpleNamespace(LOADS=[{"n": SPEC.load_n, "at": load.point, "dir": "-z", "class": "short"}],
                                        SUPPORT="-x"))
    r = Report()
    fea.check_fea(r, declared, shape_to_mesh(a.solid), "PETG", "-y", cache=None, path=toml)
    level = {c.name: c.level for c in r.checks}["FEA"]
    assert level == "ok", [c.message for c in r.checks]


# --- review fixes -----------------------------------------------------------------------------------


@pytest.mark.parametrize("style", ["hitech", "gaudi"])
def test_tuning_starts_from_an_arm_wide_enough_for_the_bars(style):
    a = cantilever_for_load(style, replace(SPEC, root_t=6, load_n=150), P)
    assert a.tunables["root_t"].value > 6


def test_an_unreached_safety_factor_is_a_warning(monkeypatch):
    import importlib

    from cadlib.style.log import drain

    cl = importlib.import_module("cadlib.style.archetypes.cantilever")
    monkeypatch.setattr(cl, "_tip_safety", lambda *a: 1.2)
    drain()
    cantilever_for_load("hitech", SPEC, P)
    warns = [n for n in drain() if n.level == "warn" and n.tool == "cantilever"]
    assert warns and "×1.2" in warns[0].message


@pytest.mark.parametrize("style", ["hitech", "gaudi"])
def test_the_strut_keeps_its_whole_end_on_the_wall(style):
    import importlib

    cl = importlib.import_module("cadlib.style.archetypes.cantilever")
    spec = replace(SPEC, driven=True)
    g = cl._frame(spec, P, cl.get_dialect(style), "-y")
    for b in cl._driven_bars(g):
        (x0, z0), (x1, z1) = sorted([b.centre[0], b.centre[-1]])
        if abs(x0) < 1e-9:
            cos = (x1 - x0) / math.hypot(x1 - x0, z1 - z0)
            if style == "gaudi":
                assert z0 == 0                                   # stands on the bed, all of it bears
            else:
                assert z0 - b.widths[0] / 2 / cos >= P.min_wall_mm - 1e-6


BUILD_ONE = """
import sys
from cadlib.config import load_profile
from cadlib.style.archetypes import CantileverSpec, cantilever
st, mat, d = sys.argv[1], sys.argv[2], sys.argv[3]
R, H, D, t, n = map(float, sys.argv[4:9])
a = cantilever(st, CantileverSpec(reach=R, height=H, depth=D, root_t=t, plate_t=6, load_n=n, driven=True),
               load_profile(material=mat), d)
assert a.solid.is_valid and len(a.solid.solids()) == 1
"""


@pytest.mark.slow
@pytest.mark.parametrize("style", ["hitech", "gaudi"])
@pytest.mark.parametrize("cfg", [
    ("PETG", "-y", 120, 90, 20, 10, 10), ("PETG", "-x", 120, 90, 20, 10, 300), ("PLA", "-y", 80, 60, 15, 8, 20),
    ("PLA", "-x", 150, 120, 25, 12, 60), ("PETG", "-y", 100, 50, 20, 10, 40), ("PLA", "-y", 60, 90, 20, 8, 10),
])
def test_driven_brackets_build_across_sizes(style, cfg):
    # each in its own process: an OCCT crash in the rounding fails this test instead of the whole run
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    run = subprocess.run([sys.executable, "-c", BUILD_ONE, style, *map(str, cfg)], cwd=root,
                         capture_output=True, text=True, timeout=600, env={**__import__("os").environ, "PYTHONPATH": str(root)})
    assert run.returncode == 0, run.stderr[-2000:]


# --- shelf layouts ----------------------------------------------------------------------------------


def _shelf_bars(kind, load_n=60):
    return lay.bracket(kind, reach=120, height=90, foot=6.0, tip=(114.4, 85.0), load_n=load_n, mat=MAT, along="shelf")


@pytest.mark.parametrize("pattern, cells", [("triangles", 1), ("isogrid", 2)])
def test_the_shelf_truss_is_a_whole_triangle_lattice(pattern, cells):
    bars = [b for b in lay.bracket("truss", reach=120, height=90, foot=6.0, tip=(114.4, 85.0), load_n=60, mat=MAT,
                                   along="shelf", pattern=pattern) if not b.along_top]
    cell = 114.4 / (3 * cells)
    chord = lambda x: 6.0 + (85.0 - 6.0) * x / 114.4                       # noqa: E731
    for b in bars:
        (xa, za), (xb, zb) = b.centre[0], b.centre[-1]
        angle = math.degrees(math.atan2(zb - za, xb - xa)) % 180
        on_chord = all(abs(z - chord(x)) < 1e-6 for x, z in b.centre)
        edge = any(x < 1e-6 or abs(z - chord(x)) < 1e-6 for x, z in b.centre)   # clipped: ends merge onto nodes
        assert on_chord or edge or min(abs(angle - a) for a in (0, 60, 120, 180)) < 1e-6   # the lattice's directions
        for x, z in b.centre:
            assert z >= chord(x) - 1e-6 and 0 <= x <= 114.4 + 1e-6 and z <= 85.0 + 1e-6   # inside the triangle
        assert math.dist(b.centre[0], b.centre[-1]) <= (1 + lay.LATTICE_MERGE) * cell or on_chord
    # the whole pattern is drawn: lattice members the LP leaves unloaded stay, at the minimum width
    assert any(b.force == 0 and b.widths[0] == MAT.min_width for b in bars)
    assert any(b.force > 0 for b in bars) and any(b.force < 0 for b in bars)


def test_an_unknown_shelf_pattern_is_refused():
    with pytest.raises(ValueError, match="triangles or isogrid"):
        cantilever("hitech", replace(SPEC, driven=True, load_along="shelf", shelf_pattern="hex"), P)


def test_the_shelf_fan_only_pushes_from_one_heel():
    bars = [b for b in _shelf_bars("arch") if not b.along_top]
    assert len(bars) >= 2
    assert all(b.force < 0 for b in bars)
    wall = {min(b.centre, key=lambda c: c[0]) for b in bars if min(c[0] for c in b.centre) < 1e-9}
    assert len({z for _, z in wall}) <= 2                                     # the heel (and the arm's root)


def test_an_unknown_load_along_is_refused():
    with pytest.raises(ValueError, match="tip or shelf"):
        cantilever("hitech", replace(SPEC, driven=True, load_along="middle"), P)


@pytest.mark.parametrize("style, pattern", [("hitech", "triangles"), ("hitech", "isogrid"), ("gaudi", "triangles")])
def test_a_shelf_bracket_builds_and_prints(style, pattern):
    from cadlib.export import shape_to_mesh

    a = cantilever(style, replace(SPEC, driven=True, load_along="shelf", load_n=60, shelf_pattern=pattern), P)
    assert a.solid.is_valid and len(a.solid.solids()) == 1
    assert_printable(shape_to_mesh(a.solid), "-y", P)


@pytest.mark.slow
@pytest.mark.parametrize("style, pattern", [("hitech", "triangles"), ("hitech", "isogrid"), ("gaudi", "triangles")])
@pytest.mark.parametrize("cfg", [
    ("PETG", "-y", 120, 90, 20, 10, 10), ("PETG", "-x", 120, 90, 20, 10, 300), ("PLA", "-y", 80, 60, 15, 8, 20),
    ("PLA", "-x", 150, 120, 25, 12, 60), ("PETG", "-y", 100, 50, 20, 10, 40), ("PLA", "-y", 60, 90, 20, 8, 10),
])
def test_shelf_brackets_build_across_sizes(style, pattern, cfg):
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    code = BUILD_ONE.replace("driven=True)", f"driven=True, load_along='shelf', shelf_pattern={pattern!r})")
    run = subprocess.run([sys.executable, "-c", code, style, *map(str, cfg)], cwd=root,
                         capture_output=True, text=True, timeout=600, env={**__import__("os").environ, "PYTHONPATH": str(root)})
    assert run.returncode == 0, run.stderr[-2000:]


def test_members_meeting_at_an_acute_angle_get_the_corner_filled():
    import importlib

    cl = importlib.import_module("cadlib.style.archetypes.cantilever")
    g = cl._frame(replace(SPEC, driven=True), P, cl.get_dialect("hitech"), "-y")
    node = (50.0, 50.0)
    narrow = [((50 + 40 * math.cos(math.radians(a)), 50 + 40 * math.sin(math.radians(a))), 2.4) for a in (30, 38)]
    (fill,) = cl._acute_fills(g, node, narrow)
    # out to where the air between the bars' sides is ACUTE_GAP walls wide, or the bars' ends
    reach = min((2.4 + cl.ACUTE_GAP * P.min_wall_mm) / (2 * math.sin(math.radians(4))), 40)
    assert fill.area == pytest.approx(0.5 * reach * reach * math.sin(math.radians(8)), rel=1e-3)
    wide = [((90.0, 50.0), 2.4), ((50.0, 90.0), 2.4)]
    assert cl._acute_fills(g, node, wide) == []
