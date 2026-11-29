"""Load-driven layouts: the ground-structure truss (hitech) and the force-density line (gaudi)."""

import math

import numpy as np
import pytest

from cadlib.structure import funicular as fn
from cadlib.structure import truss as tr


# --- ground structure ------------------------------------------------------------------------------


def _michell(sigma_t, sigma_c, n=16, room=1.0):
    # a load P at distance L from a supported line (x = 0), room above and below
    L, P = 1.0, 1.0
    nodes = tr.grid((0.0, L), (-room, room), n)
    fixed = np.flatnonzero(np.isclose(nodes[:, 0], 0.0))
    tip = int(np.argmin(np.linalg.norm(nodes - [L, 0.0], axis=1)))
    return tr.ground_structure(nodes, fixed, {tip: (0.0, -P)}, sigma_t, sigma_c)


def test_michell_two_bar_volume():
    lay = _michell(1.0, 1.0)
    assert lay.volume == pytest.approx(2.0, rel=1e-4)
    kept = [m for m in lay.members if m.area > 1e-6]
    assert len(kept) == 2
    slopes = sorted(abs(m.b[1] - m.a[1]) / abs(m.b[0] - m.a[0]) for m in kept)
    assert slopes == pytest.approx([1.0, 1.0], abs=1e-6)
    assert sorted(np.sign(m.force) for m in kept) == [-1, 1]          # one tie, one strut


def test_unequal_strengths_volume():
    # the strut runs at 1/√(σt/σc) = 1.41: the wall must reach past ±1.41
    lay = _michell(0.5, 1.0, n=16, room=1.5)
    assert lay.volume == pytest.approx(2.0 / math.sqrt(0.5), rel=0.03)


def test_member_adding_matches_the_full_problem():
    full = _michell(1.0, 1.0, n=8)
    nodes = tr.grid((0.0, 1.0), (-1.0, 1.0), 8)
    fixed = np.flatnonzero(np.isclose(nodes[:, 0], 0.0))
    tip = int(np.argmin(np.linalg.norm(nodes - [1.0, 0.0], axis=1)))
    every = tr.ground_structure(nodes, fixed, {tip: (0.0, -1.0)}, 1.0, 1.0, adaptive=False)
    assert full.volume == pytest.approx(every.volume, rel=1e-6)


def test_a_domain_keeps_bars_inside():
    # an L-shaped domain: no bar may cross the cut-out corner (x > 0.5 and y > 0)
    nodes = tr.grid((0.0, 1.0), (-1.0, 1.0), 10)
    inside = lambda pts: ~((pts[:, 0] > 0.5 + 1e-9) & (pts[:, 1] > 1e-9))
    nodes = nodes[inside(nodes)]
    fixed = np.flatnonzero(np.isclose(nodes[:, 0], 0.0))
    tip = int(np.argmin(np.linalg.norm(nodes - [1.0, 0.0], axis=1)))
    lay = tr.ground_structure(nodes, fixed, {tip: (0.0, -1.0)}, 1.0, 1.0, inside=inside)
    for m in lay.members:
        pts = np.linspace(m.a, m.b, 20)
        assert inside(pts).all()


def test_struts_are_sized_up_for_buckling():
    lay = tr.Layout([tr.Member((0.0, 0.0), (100.0, 0.0), -500.0, 0.0),
                     tr.Member((0.0, 50.0), (100.0, 0.0), 500.0, 0.0)], 0.0)
    strut, tie = tr.size_members(lay, depth=10.0, young=2000.0, min_width=0.8, sigma_t=40.0, sigma_c=40.0)
    assert tie.width == pytest.approx(500 / (40 * 10))                 # strength: 1.25 mm
    i_need = 500 * 100**2 / (math.pi**2 * 2000)                         # Euler, K = 1
    assert strut.width == pytest.approx((12 * i_need / 10) ** (1 / 3))
    assert strut.width > tie.width
    thin = tr.size_members(tr.Layout([tr.Member((0.0, 0.0), (10.0, 0.0), 1.0, 0.0)], 0.0), depth=10.0,
                           young=2000.0, min_width=0.8, sigma_t=40.0, sigma_c=40.0)
    assert thin[0].width == 0.8


def test_joint_cost_trims_short_bars():
    nodes = tr.grid((0.0, 1.0), (-1.0, 1.0), 12)
    fixed = np.flatnonzero(np.isclose(nodes[:, 0], 0.0))
    tip = int(np.argmin(np.linalg.norm(nodes - [1.0, 0.0], axis=1)))
    plain = tr.ground_structure(nodes, fixed, {tip: (0.0, -1.0)}, 1.0, 1.0)
    costly = tr.ground_structure(nodes, fixed, {tip: (0.0, -1.0)}, 1.0, 1.0, joint_cost=0.1)
    assert len([m for m in costly.members if m.area > 1e-6]) <= len([m for m in plain.members if m.area > 1e-6])


def test_merged_chains_have_no_mid_nodes():
    lay = _michell(1.0, 1.0)
    for m in lay.members:
        assert np.linalg.norm(np.asarray(m.b) - m.a) > 0.5    # each 45 degree bar is one member


# --- force density ---------------------------------------------------------------------------------


def test_third_point_loads():
    xyz = np.array([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0], [3.0, 0.0]])
    edges = [(0, 1), (1, 2), (2, 3)]
    loads = np.array([[0, 0], [0, -1.0], [0, -1.0], [0, 0]])
    out, forces = fn.force_density(xyz, edges, np.ones(3), [0, 3], loads)
    assert out[1, 1] == pytest.approx(-1.0) and out[2, 1] == pytest.approx(-1.0)
    assert forces == pytest.approx([math.sqrt(2), 1.0, math.sqrt(2)])


def test_catenary_sag():
    line = fn.hanging_chain((-1.0, 0.0), (1.0, 0.0), w=1.0, h=1.0, n=400)
    assert -line[:, 1].min() == pytest.approx(math.cosh(1.0) - 1.0, rel=1e-3)


def test_parabola_sag_for_a_load_per_horizontal_length():
    w, L, H = 2.0, 10.0, 25.0
    xs = np.linspace(0, L, 101)
    ys = fn.thrust_line(xs, [(x, w * (L / 100)) for x in xs[1:-1]], (0.0, 0.0), (L, 0.0), H)
    assert -ys.min() == pytest.approx(w * L**2 / (8 * H), rel=1e-3)


def test_a_single_end_load_gives_a_straight_strut():
    xs = np.linspace(0, 80, 41)
    ys = fn.thrust_line(xs, [(80.0, 20.0)], (0.0, 0.0), (80.0, 60.0), 10.0)
    assert ys == pytest.approx(xs * 60 / 80)


# --- review fixes -----------------------------------------------------------------------------------


@pytest.mark.parametrize("rounds", [1, 2, 3])
def test_running_out_of_rounds_keeps_forces_on_their_bars(monkeypatch, rounds):
    monkeypatch.setattr(tr, "ROUNDS", rounds)
    nodes = tr.grid((0.0, 2.0), (0.0, 1.0), 10)
    fixed = np.flatnonzero(np.isclose(nodes[:, 0], 0.0))
    tip = int(np.argmin(np.linalg.norm(nodes - [2.0, 1.0], axis=1)))
    lay = tr.ground_structure(nodes, fixed, {tip: (0.0, -1.0)}, 1.0, 1.0)
    # every free node balances: the forces belong to the bars they are drawn on
    net = {}
    for m in lay.members:
        e = (np.asarray(m.b) - m.a) / m.length
        net[m.a] = net.get(m.a, 0) + m.force * e
        net[m.b] = net.get(m.b, 0) - m.force * e
    for pt, f in net.items():
        if pt[0] > 1e-9 and pt != tuple(nodes[tip]):
            assert np.linalg.norm(f) < 1e-6


def test_a_discount_is_seen_by_the_member_adding():
    # a cheap long bar (discounted) that the short start set lacks must still be found
    nodes = tr.grid((0.0, 1.0), (-1.0, 1.0), 8)
    fixed = np.flatnonzero(np.isclose(nodes[:, 0], 0.0))
    tip = int(np.argmin(np.linalg.norm(nodes - [1.0, 0.0], axis=1)))
    cheap = lambda a, b: np.where(np.isclose(a[:, 1], b[:, 1]) & (np.abs(a[:, 0] - b[:, 0]) > 0.5), 0.01, 1.0)
    full = tr.ground_structure(nodes, fixed, {tip: (0.0, -1.0)}, 1.0, 1.0, discount=cheap, adaptive=False)
    adds = tr.ground_structure(nodes, fixed, {tip: (0.0, -1.0)}, 1.0, 1.0, discount=cheap)
    cost = lambda lay: sum(m.length * m.area * (0.01 if abs(m.a[1] - m.b[1]) < 1e-9 and abs(m.a[0] - m.b[0]) > 0.5
                                                else 1.0) for m in lay.members)
    assert cost(adds) == pytest.approx(cost(full), rel=1e-6)


# --- several load cases (shelf layouts) ------------------------------------------------------------


def _michell_nodes(n=8):
    nodes = tr.grid((0.0, 1.0), (-1.0, 1.0), n)
    fixed = np.flatnonzero(np.isclose(nodes[:, 0], 0.0))
    tip = int(np.argmin(np.linalg.norm(nodes - [1.0, 0.0], axis=1)))
    return nodes, fixed, tip


def test_one_load_case_matches_the_single_case_solver():
    nodes, fixed, tip = _michell_nodes()
    one = tr.ground_structure_cases(nodes, fixed, [{tip: (0.0, -1.0)}], 1.0, 1.0)
    assert one.volume == pytest.approx(2.0, rel=1e-4)


def test_a_reversing_load_keeps_the_two_bars_with_both_signs():
    # down and up, one at a time: the same ±45° bars, each a tie in one case and a strut in the other
    nodes, fixed, tip = _michell_nodes()
    lay = tr.ground_structure_cases(nodes, fixed, [{tip: (0.0, -1.0)}, {tip: (0.0, 1.0)}], 1.0, 1.0)
    assert lay.volume == pytest.approx(2.0, rel=1e-4)
    kept = [m for m in lay.members if m.area > 1e-6]
    assert len(kept) == 2
    for m in kept:
        assert m.peaks == pytest.approx((math.sqrt(0.5), math.sqrt(0.5)), rel=1e-4)


def test_compression_only_bars_never_pull():
    nodes, fixed, tip = _michell_nodes()
    push = lambda a, b: np.ones(len(a), bool)                                  # noqa: E731
    lay = tr.ground_structure_cases(nodes, fixed, [{tip: (-1.0, -0.2)}], 1.0, 1.0, compression_only=push)
    assert all(m.peaks[0] < 1e-9 for m in lay.members)
    with pytest.raises(ValueError, match="carries the loads"):              # a tip load away from the wall pulls
        tr.ground_structure_cases(nodes, fixed, [{tip: (1.0, 0.0)}], 1.0, 1.0, compression_only=push)


def test_a_minimum_area_drops_barely_loaded_bars():
    nodes, fixed, _ = _michell_nodes(n=6)
    tops = np.flatnonzero(np.isclose(nodes[:, 1], 1.0) & (nodes[:, 0] > 1e-9))
    cases = [{int(i): (0.0, -1.0)} for i in tops]
    plain = tr.ground_structure_cases(nodes, fixed, cases, 1.0, 1.0)
    printed = tr.ground_structure_cases(nodes, fixed, cases, 1.0, 1.0, min_area=0.5, rounds=4)
    count = lambda lay: len([m for m in lay.members if m.area > 1e-6])        # noqa: E731
    assert count(printed) < count(plain)
    printed_volume = lambda lay: sum(m.length * max(m.area, 0.5) for m in lay.members)   # noqa: E731
    assert printed_volume(printed) < printed_volume(plain)


def test_a_member_carrying_both_ways_is_sized_for_both():
    m = tr.Member((0.0, 0.0), (100.0, 0.0), 500.0, 0.0, envelope=(500.0, 300.0))
    (s,) = tr.size_members(tr.Layout([m], 0.0), depth=10.0, young=2000.0, min_width=0.8, sigma_t=40.0, sigma_c=40.0)
    i_need = 300 * 100**2 / (math.pi**2 * 2000)
    assert s.width == pytest.approx(max(500 / 400, (12 * i_need / 10) ** (1 / 3)))
    assert s.force == 500.0
