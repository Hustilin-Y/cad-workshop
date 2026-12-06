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
FLOOR_SHARE = 0.045         # a member's least width: this share of the design section's diagonal (roadmap 7e)
WIDTH_STEP = 0.5            # widths rounded up to this, mm: a few deliberate sizes
MERGE_FLOORS = 2.0          # key points closer than this many floors merge into one joint
MINOR_SHARE = 0.15           # a key-frame bar under this share of the largest force loses its key point
MINOR_ROUNDS = 3             # and the truss is solved again, at most this many times
CHORD_FLOORS = 2.0           # a bar within this many floors of a pad, and
CHORD_DEG = 20.0             # within this angle of it, carries the pad's spread load in bending
WEB_SHARE = 0.5              # hitech-warren: a web diagonal's width / the members' floor
BAY_FLOORS = 3.0             # hitech-warren: a bay's length / the members' floor
KEY_JOINT = 15.0             # a bar costs as if it were this many floors longer: two or three bars, not a web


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

    return solve(nodes, fixed, cases, inside, sigma, young, depth, min_width, reach=REACH * step,
                 joint_cost=(JOINT if joint is None else joint) * step, compression_only=compression_only,
                 safety=safety, tol=0.05 * step)


def solve(nodes: np.ndarray, fixed: set, cases, inside, sigma: float, young: float, depth: float,
          min_width: float, *, reach: float = np.inf, joint_cost: float = 0.0, compression_only: bool = False,
          safety: float = 1.0, tol: float = 0.1):
    """Sized bars [(a, b, width, force)] of the least-volume truss on `nodes` (`fixed`: indices held),
    every pair closer than `reach` whose bar stays `inside` a candidate (see `layout`)."""
    from ...structure.truss import Layout, ground_structure_cases, size_members

    if not fixed:
        raise ValueError("hitech: no truss node lies on a support")
    i, j = np.triu_indices(len(nodes), k=1)
    d = np.linalg.norm(nodes[j] - nodes[i], axis=1)
    near = (d <= reach) & (d > 1e-9)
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
        through[start:start + 256] = ((t > 1e-6) & (t < 1 - 1e-6) & (off < tol)).any(axis=1)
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
                                 joint_cost=joint_cost, min_area=min_width * depth, rounds=REWEIGHT_ROUNDS,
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


def style_floor(result: TopoResult) -> float:
    """A member's least width: FLOOR_SHARE of the design section's diagonal, never under two walls,
    rounded up to WIDTH_STEP (7 mm on a 126 x 90 bracket)."""
    d = result.design
    z = 0.5 * (d.z_range[0] + d.z_range[1])
    edge = _section_edge(result.domain, z, 5.0)
    diag = float(np.linalg.norm(edge.max(axis=0) - edge.min(axis=0)))
    w = max(2 * result.p.min_wall_mm, FLOOR_SHARE * diag)
    return WIDTH_STEP * math.ceil(w / WIDTH_STEP - 1e-9)


def _zone_line(load) -> tuple[np.ndarray, np.ndarray]:
    """The two ends (2D) of a contact zone's points along their long direction."""
    flat = np.unique(np.round(np.asarray(load.zone)[:, :2], 6), axis=0)
    c = flat.mean(axis=0)
    u = np.linalg.svd(flat - c, full_matrices=False)[2][0]
    t = (flat - c) @ u
    return flat[int(np.argmin(t))], flat[int(np.argmax(t))]


def _load_points(load, inset: float = 0.0) -> list[tuple[np.ndarray, np.ndarray]]:
    """[(2D point, force)] the truss takes a load at: its point; for a pad (a board resting on the
    part) its two ends, `inset` mm in from each end and from the surface, half the force each (the same
    moment at the support as the spread load, whose bending between them `pad_chords` adds); for an
    eye or a face the middle of its zone."""
    f = load.force_n * np.asarray(load.dir[:2], float)
    if load.zone is None:
        return [(np.asarray(load.at[:2], float), f)]
    if load.contact[0] != "pad":
        return [(np.asarray(load.zone)[:, :2].mean(axis=0), f)]
    a, b = _zone_line(load)
    u = (b - a) / max(float(np.linalg.norm(b - a)), 1e-9)
    down = np.asarray(load.dir[:2], float)
    return [(a + u * inset + down * inset, f / 2), (b - u * inset + down * inset, f / 2)]


def pad_chords(bars, loads, sigma: float, thickness: float, floor: float):
    """The bars that run along a pad, widened (in WIDTH_STEP steps) to carry the pad's spread load in
    bending between their ends at the allowable stress `sigma`: a simply supported span, M = q L² / 8."""
    pads = [(l, *_zone_line(l)) for l in loads if l.zone is not None and l.contact and l.contact[0] == "pad"]
    if not pads:
        return bars
    out = []
    for a, b, w, force in bars:
        need = w
        for l, p0, p1 in pads:
            seg = p1 - p0
            length = float(np.linalg.norm(seg))
            def off(q):
                t = np.clip((q - p0) @ seg / length**2, 0.0, 1.0)
                return float(np.linalg.norm(q - (p0 + t * seg)))
            along = abs(float((b - a) @ seg)) / (float(np.linalg.norm(b - a)) * length + 1e-12)
            if max(off(a), off(b)) > CHORD_FLOORS * floor or along < math.cos(math.radians(CHORD_DEG)):
                continue
            q = l.force_n / length
            span = float(np.linalg.norm(b - a))
            h = math.sqrt(6 * q * span**2 / 8 / (sigma * thickness))
            need = max(need, math.ceil(h / WIDTH_STEP) * WIDTH_STEP)
        out.append((a, b, need, force))
    return out


def _section_edge(domain, z: float, step: float) -> np.ndarray:
    """Points every `step` mm along the design domain's section at height z."""
    from ..domain import to_manifold

    out = []
    for lp in to_manifold(domain).slice(float(z)).to_polygons():
        lp = np.asarray(lp, float)
        for a, b in zip(lp, np.roll(lp, -1, axis=0)):
            n = max(1, int(np.linalg.norm(b - a) / step))
            out.extend(a + (b - a) * t for t in np.arange(n) / n)
    return np.asarray(out, float).reshape(-1, 2)


def _held_keep_test(result: TopoResult, z: float, grow: float, held):
    """points -> within `grow` of a kept solid whose section touches the support (a wall plate)."""
    import manifold3d as mf

    from ..domain import to_manifold

    loops = []
    for k in result.keep:
        cs = to_manifold(k).slice(float(z))
        own = [np.asarray(lp, float) for lp in cs.to_polygons() if len(lp) >= 3]
        if not own or not any(held(lp).any() for lp in own):
            continue
        loops += [np.asarray(lp, float) for lp in cs.offset(grow, mf.JoinType.Round).to_polygons() if len(lp) >= 3]
    if not loops:
        return lambda pts: np.zeros(len(np.atleast_2d(pts)), bool)
    return _inside_test(loops, 0.0, [])


def _keep_test(result: TopoResult, z: float, inset: float):
    """points -> inside a kept solid's section (shrunk by `inset`)."""
    import manifold3d as mf

    from ..domain import to_manifold

    loops = []
    for k in result.keep:
        cs = to_manifold(k).slice(float(z))
        if inset:
            cs = cs.offset(-inset, mf.JoinType.Round)
        loops += [np.asarray(lp, float) for lp in cs.to_polygons() if len(lp) >= 3]
    if not loops:
        return lambda pts: np.zeros(len(np.atleast_2d(pts)), bool)
    return _inside_test(loops, 0.0, [])


def smooth(bars, fillet: float = 0.8) -> list[np.ndarray]:
    """The bars as one smooth outline (plain, roadmap 7e): strips with round ends, every inside corner
    rounded by a closing of `fillet` times the widest bar."""
    import manifold3d as mf

    parts, widest = [], 0.0
    for a, b, w, _ in bars:
        widest = max(widest, w)
        u = (b - a) / max(np.linalg.norm(b - a), 1e-12)
        n = np.array([-u[1], u[0]]) * w / 2
        quad = np.array([a + n, b + n, b - n, a - n])
        if 0.5 * float(np.sum(quad[:, 0] * np.roll(quad[:, 1], -1) - np.roll(quad[:, 0], -1) * quad[:, 1])) < 0:
            quad = quad[::-1]
        parts.append(mf.CrossSection([quad.tolist()]))
        for end in (a, b):
            parts.append(mf.CrossSection.circle(w / 2, SEGMENTS).translate((float(end[0]), float(end[1]))))
    union = mf.CrossSection.batch_boolean(parts, mf.OpType.Add)
    r = fillet * widest
    union = union.offset(r, mf.JoinType.Round).offset(-r, mf.JoinType.Round)
    return [np.asarray(lp, float) for lp in union.to_polygons() if len(lp) >= 3]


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
    meets: dict[tuple, int] = {}
    for a, b, _, _ in bars:
        for end in (a, b):
            key = (round(float(end[0]), 4), round(float(end[1]), 4))
            meets[key] = meets.get(key, 0) + 1
    for (x, y), w in widest.items():
        # a disc wider than the bar marks a real joint (three bars or more); elsewhere a round end the
        # bar's own width closes the corner without a blob
        r = NODE * w / 2 if meets[(x, y)] >= 3 else w / 2
        parts.append(mf.CrossSection.circle(r, SEGMENTS).translate((x, y)))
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

        def held(pts, band=0.5 * min_width):
            p3 = np.column_stack([pts, np.full(len(pts), z_mid)])
            mask = np.zeros(len(pts), bool)
            for r in areas:
                mask |= r.contains(p3, bounds3, band)
            return mask

        from ...loads import cases_of

        floor = style_floor(result)
        cases = [[pt for l in g for pt in _load_points(l, floor / 2)] for _, g in cases_of(result.loads)]
        # a pad's end on a held face, or on a kept solid that is itself held (the wall plate), goes
        # straight into the support
        on_plate = _held_keep_test(result, z_mid, floor, held) if areas else (lambda pts: np.zeros(len(pts), bool))
        cases = [[(q, f) for q, f in case if not ((areas and held(q[None], floor)[0]) or on_plate(q[None])[0])]
                 for case in cases]
        sigma = self._sigma(result)
        # a load often acts at a hole's centre (an eye, a pin): bars may reach it across the hole
        discs = discs + [(pt, LOAD_DISC * min_width) for case in cases for pt, _ in case]
        self.within = _domain_test(result.domain, z_mid, -min_width / 4, discs)
        try:                                  # roadmap 7e: a few bars between the outline's key points
            bars = self._key_frame(result, loops, pins, held if areas else None, cases, sigma, floor,
                                   z_mid, compression_only)
            bars = pad_chords(bars, result.loads, sigma, d.thickness, floor)
            notes.append(f"{self.name}: members at least {floor:.1f} mm wide (the style's proportion), "
                         "wider where the load needs")
            return bars, loops, notes, d
        except ValueError:
            notes.append(f"{self.name}: no frame on the outline's key points, the bars follow a grid")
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
        bars = pad_chords(bars, result.loads, sigma, d.thickness, min_width)
        if grow != GROW_RETRIES[0]:
            notes.append(f"{self.name}: the optimised outline is too slender for a truss, the bars reach "
                         + ("over the whole design domain" if grow >= 1e3 else f"{grow:g} grid steps past it"))
        return bars, loops, notes, d

    def _key_frame(self, result, loops, pins, held, cases, sigma, floor, z_mid, compression_only):
        """The least-volume truss on the outline's key points (skeleton.key_points), the support points
        and the loads, members at least `floor` wide."""
        from .skeleton import key_points, merge_points

        merge = MERGE_FLOORS * floor
        keys = key_points(loops, merge)
        keys = keys[self.within(keys)] if len(keys) else keys
        inner = _keep_test(result, z_mid, floor / 2)
        if len(keys):
            keys = keys[~inner(keys)]                  # the kept solids (a wall plate) are drawn anyway
        fixed_pts = [np.asarray(q, float) for q in pins]
        if held is not None:
            edge = _section_edge(result.domain, z_mid, 1.0)
            on = edge[held(edge)]
            free = edge[~held(edge)]
            if len(on) and len(free):                   # half a member in from the held edge's ends: not clipped
                on = on[np.min(np.linalg.norm(on[:, None] - free[None], axis=2), axis=1) >= floor / 2]
            if len(on):
                fixed_pts += list(merge_points(on, merge))
        loads = [np.asarray(pt, float) for case in cases for pt, _ in case]
        special = fixed_pts + loads
        if len(keys) and special:
            far = np.min(np.linalg.norm(keys[:, None] - np.array(special)[None], axis=2), axis=1) > merge
            keys = keys[far]
        nodes = np.vstack([keys.reshape(-1, 2)] + [np.array(special)])
        nodes = np.unique(np.round(nodes, 6), axis=0)
        fixed = set(np.flatnonzero(held(nodes)).tolist()) if held is not None else set()
        for q in pins:
            fixed.add(int(np.argmin(np.linalg.norm(nodes - q, axis=1))))
        special_set = {(round(float(q[0]), 6), round(float(q[1]), 6)) for q in special}
        for _ in range(MINOR_ROUNDS):
            bars = solve(nodes, fixed, cases, self.within, sigma, result.young, result.design.thickness, floor,
                         joint_cost=KEY_JOINT * floor, compression_only=compression_only, safety=result.target,
                         tol=0.25 * floor)
            # a bar that carries a small share of the largest force is drawn at the full floor all the
            # same: a member without a purpose. The key point it hangs on goes, and the truss is solved again.
            top = max(abs(f) for *_, f in bars)
            drop = set()
            for a, b, _, f in bars:
                if abs(f) < MINOR_SHARE * top:
                    for end in (a, b):
                        key = (round(float(end[0]), 6), round(float(end[1]), 6))
                        if key not in special_set:
                            drop.add(key)
            if not drop:
                break
            keep_rows = [i for i, q in enumerate(nodes) if (round(float(q[0]), 6), round(float(q[1]), 6)) not in drop]
            renum = {old: new for new, old in enumerate(keep_rows)}
            nodes = nodes[keep_rows]
            fixed = {renum[i] for i in fixed if i in renum}
        return [(a, b, WIDTH_STEP * math.ceil(w / WIDTH_STEP - 1e-9), f) for a, b, w, f in bars]

    @staticmethod
    def _sigma(result: TopoResult) -> float:
        """The allowable stress of a bar: the strength along the layers over the target, or across them
        when the slab stands with its layers across the elevation."""
        pl = result.plastic
        strength = pl.xy if result.design.up_axis is None else min(pl.xy, pl.z_printed)
        return strength / result.target


def warren(bars, bay: float, width: float):
    """An even Warren web (equal bays, zig-zag diagonals) in the largest panel: between the two bars
    that meet at an angle under 90° and enclose the most area. Its points run from the shared node
    outward at `bay` mm along the shorter bar."""
    best, area = [], 0.0
    for i, (a1, b1, *_ ) in enumerate(bars):
        for a2, b2, *_ in bars[i + 1:]:
            ends = [(p, q) for p in (a1, b1) for q in (a2, b2) if np.linalg.norm(p - q) < 1e-6]
            if not ends:
                continue
            node = ends[0][0]
            far1 = b1 if np.allclose(a1, node) else a1
            far2 = b2 if np.allclose(a2, node) else a2
            u1, u2 = far1 - node, far2 - node
            l1, l2 = float(np.linalg.norm(u1)), float(np.linalg.norm(u2))
            if float(u1 @ u2) / (l1 * l2) <= 0:                       # 90° or wider: no panel between
                continue
            panel = 0.5 * abs(float(u1[0] * u2[1] - u1[1] * u2[0]))
            if panel <= area:
                continue
            n = max(2, int(round(min(l1, l2) / bay)))
            pts1 = [node + u1 * k / n for k in range(1, n + 1)]
            pts2 = [node + u2 * (k - 0.5) / n for k in range(1, n + 1)]
            web = []
            for k in range(n):
                web.append((pts1[k], pts2[k], width, 0.0))
                if k + 1 < n:
                    web.append((pts2[k], pts1[k + 1], width, 0.0))
            best, area = web, panel
    return best


class Warren(Hitech):
    """hitech with an even Warren web between its members (the owner's option, off by default): the
    members carry the load as sized, the web is drawn at WEB_SHARE of the floor, equal bays."""

    name = "hitech-warren"

    def __call__(self, result: TopoResult):
        from ..surface import solid_2d

        bars, _, notes, d = self.bars(result)
        floor = style_floor(result)
        width = max(math.ceil(WEB_SHARE * floor / WIDTH_STEP) * WIDTH_STEP, 2 * result.p.min_wall_mm)
        web = warren(bars, BAY_FLOORS * floor, width)
        notes.append(f"{self.name}: {len(bars)} members and a Warren web of {len(web)} diagonals, {width:.1f} mm "
                     "(the members carry the load as sized, the web stiffens and is the style)")
        return solid_2d(d, draw(bars + web), result.domain, result.keep, result.avoid), notes


class Smooth(Hitech):
    """plain (roadmap 7e): the same few load-sized members as hitech, drawn smooth with round joints;
    in 3D the optimised surface as is."""
    name = "plain"

    def __call__(self, result: TopoResult):
        from ..surface import solid_2d

        if not result.planar:
            return Skin.__call__(self, result)
        bars, loops, notes, d = self.bars(result)
        notes.append(f"plain: {len(bars)} smooth members, {min(w for *_, w, _ in bars):.1f}-"
                     f"{max(w for *_, w, _ in bars):.1f} mm wide (sized for ×{result.target:g})")
        return solid_2d(d, smooth(bars), result.domain, result.keep, result.avoid), notes
