"""hitech skin: the least-volume truss inside the optimised outline (roadmap 7d, the owner's choice A).

The optimiser has put material where the load runs; the truss may only run there too. Candidate nodes
sit on a square grid inside the outline (grown by GROW grid steps: the optimised members are often
thinner than a grid step), plus the load
points and the supports (a screw bore's centre, the grid nodes inside a face or box support). Every
pair of nodes closer than REACH grid steps whose bar stays inside is a candidate, the multiple-load-
case linear programme of cadlib.structure.truss picks and sizes the bars (strength over the target
safety, Euler buckling for struts, at least two walls), reweighted so barely loaded bars drop out.
The bars are drawn as straight strips with a disc at every node, in Manifold's 2D cross-sections,
then extruded through the slab with the keep and avoid solids like the plain outline.
"""

from __future__ import annotations

import math

import numpy as np

from . import Skin, TopoResult

GRID_STEPS = 16             # grid steps across the outline's larger side
GROW = 1.0                  # the outline is grown by this many grid steps for the bars (the optimised members are thin)
GROW_RETRIES = (GROW, 2.0, 4.0, 1e4)   # wider when no truss fits (1e4: the whole domain)
REACH = 2.9                 # candidate bars join nodes up to this many grid steps apart
NODE = 1.5                  # node disc diameter / the widest bar at the node
REWEIGHT_ROUNDS = 8
LOAD_DISC = 3.0             # bars may cross this many bar widths round a load point
DRAW_MIN = 0.02             # bars under this share of the largest force are not drawn
JOINT = 1.0                 # a bar costs as if it were this many grid steps longer: fewer, longer bars
SEGMENTS = 32


def _inside_test(loops: list[np.ndarray], grow: float, discs: list[tuple[np.ndarray, float]]):
    import manifold3d as mf
    from matplotlib.path import Path

    cs = mf.CrossSection([lp.tolist() for lp in loops], mf.FillRule.EvenOdd)
    if grow > 0:
        cs = cs.offset(grow, mf.JoinType.Round)
    paths = [Path(np.asarray(lp)) for lp in cs.to_polygons() if len(lp) >= 3]

    def inside(pts: np.ndarray) -> np.ndarray:
        pts = np.atleast_2d(pts)
        out = np.zeros(len(pts), bool)
        for pth in paths:
            out ^= pth.contains_points(pts)
        for c, r in discs:
            out |= np.linalg.norm(pts - c, axis=1) <= r
        return out

    return inside


def _domain_test(domain, z: float, inset: float, discs):
    """points (k, 2) -> inside the domain's section at height z, shrunk by `inset` (negative: grown a
    little, so nodes on its edge, where the supports are, count; bore discs allowed)."""
    import manifold3d as mf

    from ..domain import to_manifold

    cs = to_manifold(domain).slice(float(z))
    if inset:
        cs = cs.offset(-inset, mf.JoinType.Round)
    loops = [np.asarray(lp, float) for lp in cs.to_polygons() if len(lp) >= 3]
    return _inside_test(loops, 0.0, list(discs))


def layout(loops: list[np.ndarray], fixed_points: list[np.ndarray], fixed_regions, cases: list[list[tuple]],
           sigma: float, young: float, depth: float, min_width: float, *, bore_discs=(),
           compression_only: bool = False, joint: float = None, within=None, safety: float = 1.0,
           grow: float = GROW):
    """Sized bars [(a, b, width, force)] of the least-volume truss inside the outline `loops`.

    `fixed_points`: support points (bore centres) held as pins; `fixed_regions(points) -> mask`: grid
    nodes held (a face or box support); `cases`: per load case [(point (2,), force (2,) N)];
    `within(points) -> mask`: the design domain's section, bars may not leave it. `sigma` is the
    allowable stress (strength over `safety`); struts are also sized for buckling under the force times
    `safety`."""
    from ...structure.truss import Layout, ground_structure_cases, size_members

    allpts = np.vstack(loops)
    lo, hi = allpts.min(axis=0), allpts.max(axis=0)
    step = max(float((hi - lo).max()) / GRID_STEPS, 1.5 * min_width)
    grown = _inside_test(loops, max(min_width / 2, grow * step), list(bore_discs))
    if within is None:
        inside = grown
    else:                                             # bars also stay inside the design domain (cut to it later)
        def inside(pts):
            pts = np.atleast_2d(pts)
            return grown(pts) & within(pts)
    gx, gy = np.meshgrid(np.arange(lo[0], hi[0] + step / 2, step), np.arange(lo[1], hi[1] + step / 2, step),
                         indexing="ij")
    grid = np.column_stack([gx.ravel(), gy.ravel()])
    nodes = grid[inside(grid)]
    extra = [np.asarray(q, float) for q in fixed_points] + [np.asarray(pt, float) for case in cases for pt, _ in case]
    keep = []
    for q in extra:                                   # drop grid nodes that crowd a support or load point
        nodes = nodes[np.linalg.norm(nodes - q, axis=1) > 0.4 * step]
        keep.append(q)
    nodes = np.vstack([nodes, np.unique(np.round(np.array(keep), 6), axis=0)])
    fixed = set(np.flatnonzero(fixed_regions(nodes)).tolist()) if fixed_regions is not None else set()
    for q in fixed_points:
        fixed.add(int(np.argmin(np.linalg.norm(nodes - q, axis=1))))
    if not fixed:
        raise ValueError("hitech: no truss node lies on a support")

    i, j = np.triu_indices(len(nodes), k=1)
    d = np.linalg.norm(nodes[j] - nodes[i], axis=1)
    near = (d <= REACH * step) & (d > 1e-9)
    i, j = i[near], j[near]
    ok = np.ones(len(i), bool)
    for t in np.linspace(0.0, 1.0, 9)[1:-1]:
        ok &= inside(nodes[i] + t * (nodes[j] - nodes[i]))
    i, j = i[ok], j[ok]
    # no bar may run through another node: it would overlap the two shorter bars (a degenerate LP, and a
    # mid node that looks braced while it braces nothing)
    through = np.zeros(len(i), bool)
    for start in range(0, len(i), 256):
        a, b = nodes[i[start:start + 256]], nodes[j[start:start + 256]]
        ab = b - a
        t = np.einsum("mkd,md->mk", nodes[None] - a[:, None], ab) / np.einsum("md,md->m", ab, ab)[:, None]
        foot = a[:, None] + t[..., None] * ab[:, None]
        off = np.linalg.norm(nodes[None] - foot, axis=2)
        through[start:start + 256] = ((t > 1e-6) & (t < 1 - 1e-6) & (off < 0.05 * step)).any(axis=1)
    pairs = np.column_stack([i[~through], j[~through]])
    if not len(pairs):
        raise ValueError("hitech: no candidate bar fits inside the outline")

    lp_cases = []
    for case in cases:
        c = {}
        for pt, f in case:
            n = int(np.argmin(np.linalg.norm(nodes - np.asarray(pt), axis=1)))
            fx, fy = c.get(n, (0.0, 0.0))
            c[n] = (fx + float(f[0]), fy + float(f[1]))
        lp_cases.append(c)
    push = (lambda a, b: np.ones(len(a), bool)) if compression_only else None
    lay = ground_structure_cases(nodes, sorted(fixed), lp_cases, sigma, sigma, pairs=pairs,
                                 joint_cost=(JOINT if joint is None else joint) * step, min_area=min_width * depth, rounds=REWEIGHT_ROUNDS,
                                 compression_only=push)
    # bars with a sliver of force only balance the pin-jointed model exactly; the printed frame has rigid
    # joints and carries that by bending, so they are not drawn (the FEA in --topo checks the frame)
    biggest = max(max(m.peaks) for m in lay.members)
    members = [m for m in lay.members if max(m.peaks) >= DRAW_MIN * biggest]
    anchors = {(round(float(x), 4), round(float(y), 4)) for x, y in nodes[sorted(fixed)]}
    anchors |= {(round(float(n[0]), 4), round(float(n[1]), 4)) for c in lp_cases for n in (nodes[k] for k in c)}
    while True:                                       # a bar left hanging by the filter goes too
        ends: dict[tuple, int] = {}
        for m in members:
            for e in (m.a, m.b):
                key = (round(e[0], 4), round(e[1], 4))
                ends[key] = ends.get(key, 0) + 1
        loose = [m for m in members if any(ends[(round(e[0], 4), round(e[1], 4))] == 1
                                           and (round(e[0], 4), round(e[1], 4)) not in anchors for e in (m.a, m.b))]
        if not loose:
            break
        members = [m for m in members if m not in loose]
    lay = Layout(_rejoin(members, anchors), lay.volume)
    # sized with the strength itself and the forces times the safety: the same widths for strength as
    # sigma = strength / safety, and Euler buckling gets the safety too
    sized = size_members(lay, depth=depth, young=young, min_width=min_width,
                         sigma_t=sigma * safety, sigma_c=sigma * safety, scale=safety)
    return [(np.asarray(m.a), np.asarray(m.b), m.width, m.force) for m in sized]


def _rejoin(members, anchors: set) -> list:
    """Straight chains through a free node with only two bars left (the filter took its bracing) become
    one member again: that node braces nothing, so the strut buckles over the chain's whole length."""
    from ...structure.truss import Member

    key = lambda e: (round(float(e[0]), 4), round(float(e[1]), 4))
    members = list(members)
    changed = True
    while changed:
        changed = False
        at: dict[tuple, list[int]] = {}
        for i, m in enumerate(members):
            for e in (m.a, m.b):
                at.setdefault(key(e), []).append(i)
        for node, ids in at.items():
            if node in anchors or len(ids) != 2:
                continue
            m1, m2 = members[ids[0]], members[ids[1]]
            o1 = m1.a if key(m1.b) == node else m1.b
            o2 = m2.a if key(m2.b) == node else m2.b
            v1, v2 = np.subtract(o1, node), np.subtract(o2, node)
            cos = float(v1 @ v2) / max(np.linalg.norm(v1) * np.linalg.norm(v2), 1e-12)
            if cos > -0.999 or (m1.force > 0) != (m2.force > 0):
                continue
            tension = max(m1.peaks[0], m2.peaks[0])
            compression = max(m1.peaks[1], m2.peaks[1])
            force = tension if tension >= compression else -compression
            joined = Member(tuple(o1), tuple(o2), force, max(m1.area, m2.area), (tension, compression))
            members = [m for k, m in enumerate(members) if k not in ids] + [joined]
            changed = True
            break
    return members


def draw(bars) -> list[np.ndarray]:
    """The bars as one 2D outline: strips and node discs united (Manifold cross-sections)."""
    import manifold3d as mf

    parts = []
    widest: dict[tuple, float] = {}
    for a, b, w, _ in bars:
        u = (b - a) / max(np.linalg.norm(b - a), 1e-12)
        n = np.array([-u[1], u[0]]) * w / 2
        quad = [a + n, b + n, b - n, a - n]
        area = 0.5 * ((quad[0][0] - quad[2][0]) * (quad[1][1] - quad[3][1])
                      - (quad[1][0] - quad[3][0]) * (quad[0][1] - quad[2][1]))
        if area < 0:
            quad = quad[::-1]
        parts.append(mf.CrossSection([[list(map(float, q)) for q in quad]]))
        for end in (a, b):
            key = (round(float(end[0]), 4), round(float(end[1]), 4))
            widest[key] = max(widest.get(key, 0.0), w)
    for (x, y), w in widest.items():
        parts.append(mf.CrossSection.circle(NODE * w / 2, SEGMENTS).translate((x, y)))
    union = mf.CrossSection.batch_boolean(parts, mf.OpType.Add)
    return [np.asarray(lp, float) for lp in union.to_polygons() if len(lp) >= 3]


class Hitech(Skin):
    name = "hitech"
    joint = JOINT

    def __call__(self, result: TopoResult):
        from ..surface import solid_2d

        bars, loops, notes, d = self.bars(result)
        widths = [w for _, _, w, _ in bars]
        notes.append(f"hitech: {len(bars)} bars inside the optimised outline, {min(widths):.1f}-{max(widths):.1f} mm "
                     f"wide (the least-volume truss, sized for ×{result.target:g})")
        return solid_2d(d, draw(bars), result.domain, result.keep, result.avoid), notes

    def bars(self, result: TopoResult, compression_only: bool = False):
        """(sized bars, the optimised outline's loops, notes, design) for this result."""
        from ...regions import Hole
        from ..domain import _regions
        from ..surface import outline_2d

        if not result.planar:
            raise ValueError(f"{self.name} skin: planar parts only (planar=True); a 3D truss is not part of 7d")
        d = result.design
        loops, notes = outline_2d(d, result.rho)
        p = result.p
        min_width = 2 * p.min_wall_mm
        z_mid = 0.5 * (d.z_range[0] + d.z_range[1])
        allpts = np.vstack(loops)
        bounds3 = (np.r_[allpts.min(axis=0), d.z_range[0]], np.r_[allpts.max(axis=0), d.z_range[1]])
        regions = _regions(result.support)
        pins, discs, areas = [], [], []
        for r in regions:
            if isinstance(r, Hole):
                c = np.asarray(r.centre[:2], float)
                pins.append(c)
                discs.append((c, r.d / 2 + min_width))
            else:
                areas.append(r)

        def held(pts):
            p3 = np.column_stack([pts, np.full(len(pts), z_mid)])
            mask = np.zeros(len(pts), bool)
            for r in areas:
                mask |= r.contains(p3, bounds3, 0.5 * min_width)
            return mask

        from ...loads import cases_of

        cases = [[(np.asarray(l.at[:2], float), l.force_n * np.asarray(l.dir[:2], float)) for l in g]
                 for _, g in cases_of(result.loads)]
        sigma = self._sigma(result)
        # a load often acts at a hole's centre (an eye, a pin): bars may reach it across the hole
        discs = discs + [(np.asarray(l.at[:2], float), LOAD_DISC * min_width) for l in result.loads]
        self.within = _domain_test(result.domain, z_mid, -min_width / 4, discs)
        # a single bending member (a light load, a thin optimised arm) has no room for a triangulated
        # truss: the bars may then reach further from the outline, at last over the whole domain
        for grow in GROW_RETRIES:
            try:
                bars = layout(loops, pins, held if areas else None, cases, sigma, result.young, d.thickness,
                              min_width, bore_discs=discs, compression_only=compression_only, joint=self.joint,
                              within=self.within, safety=result.target, grow=grow)
                break
            except ValueError:
                if grow == GROW_RETRIES[-1] or compression_only:
                    raise
        if grow != GROW_RETRIES[0]:
            notes.append(f"{self.name}: the optimised outline is too slender for a truss, the bars reach "
                         + ("over the whole design domain" if grow >= 1e3 else f"{grow:g} grid steps past it"))
        return bars, loops, notes, d

    @staticmethod
    def _sigma(result: TopoResult) -> float:
        """The allowable stress of a bar: the strength along the layers over the target, or across them
        when the slab stands with its layers across the elevation."""
        pl = result.plastic
        strength = pl.xy if result.design.up_axis is None else min(pl.xy, pl.z_printed)
        return strength / result.target
