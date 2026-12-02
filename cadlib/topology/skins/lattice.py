"""parametric and biomech skins: a stress-graded lattice inside the optimised outline (roadmap 7d).

A lattice needs room, so these skins ask the optimiser for members MEMBER_CELLS cells wide (its
filter radius) and for an envelope sized to TARGET_FACTOR times the safety, which the lattice then
lightens where the stress is low. The outline, shrunk by a solid rim, is cut by
`cadlib.style.lattice`: parametric a hex grid, biomech organic cells over triangles stretched along the
principal stress (as 7b). The bar of each cell comes from the stress there through
`cadlib.lattice_field` (Gibson-Ashby: the relative density a cell of the plastic needs at that stress),
and a cell that would need more than SOLID of the solid's density is not cut at all, so the loaded
paths stay solid and the lattice lightens what carries little. The stress is the voxel stress of the
optimised density (the class-weighted loads, the worst case per voxel).
"""

from __future__ import annotations

import math

import numpy as np

from . import Skin, TopoResult

TARGET_FACTOR = 3.0         # the envelope is sized for this many times the safety: the lattice then takes the slack
WIDEN_ROUNDS = 3
SLIVER_MM = 0.15            # material thinner than twice this is dropped from the lattice outline
STRIP_CELL_WALLS = 4.0      # the smallest cell chained along a slender member / min_wall
PANEL_BAR_WALLS = 1.0       # a panel cell's bar / min_wall (stepped up to the members' width step)
PANEL_CELL_FLOORS = 1.2     # a panel's cell: this many member floors (8.4 mm on the 60 N bracket)
SOLID = 0.8                 # cells that need more than this relative density stay solid
EDGE_MM = 0.5               # sampling of curved hole edges


class LatticeSkin(Skin):
    def __init__(self, name: str):
        self.name = name
        if name == "parametric":
            self.kind, self.cell_walls, self.bar_walls, self.topology, self.stretch = "hex", 5.0, 2.5, "voronoi", 1.0
        else:
            self.kind, self.cell_walls, self.bar_walls, self.topology, self.stretch = "organic", 5.0, 2.5, "delaunay", 1.6

    MEMBER_CELLS = 3.0      # members at least this many cells wide
    target_factor = TARGET_FACTOR

    def member_mm(self, p) -> float:
        return self.MEMBER_CELLS * self.cell_walls * p.min_wall_mm

    def __call__(self, result: TopoResult):
        import manifold3d as mf
        from build123d import Face, Plane, Wire
        from scipy.spatial import cKDTree

        from ...lattice_field import C_BENDING, C_STRETCH, N_BENDING, N_STRETCH, required_density
        from ...style.lattice import lattice
        from ..surface import outline_2d, solid_2d

        if not result.planar:
            if self.name != "parametric":
                raise ValueError(f"{self.name} skin: planar parts only; in 3D the parametric skin is a gyroid")
            return gyroid(result, self.target_factor)
        panelled = self._panels(result)
        if panelled is not None:
            return panelled
        return self._members(result)

    def _panels(self, result: TopoResult):
        """(body, notes) of the roadmap 7e look: the few load-sized members of the plain skin as a frame,
        and every panel the frame encloses (with the kept solids, a wall plate) filled with an even
        lattice, like the old cantilever gusset; None when the frame encloses nothing."""
        from dataclasses import replace

        import manifold3d as mf
        from build123d import Face

        from ...style.lattice import lattice
        from ..domain import to_manifold
        from ..surface import solid_2d
        from .hitech import WIDTH_STEP, Smooth, smooth, style_floor

        d, p = result.design, result.p
        try:
            frame_skin = Smooth()
            frame_skin.name = self.name                     # its notes under this skin's name
            # the members are solid and carry the whole load: sized for the plain target, not the
            # raised one the lattice envelope is optimised for (target_factor)
            base = replace(result, target=result.target / self.target_factor)
            bars, _, notes, _ = frame_skin.bars(base)
        except ValueError:
            return None
        z = 0.5 * (d.z_range[0] + d.z_range[1])
        frame = mf.CrossSection([lp.tolist() for lp in smooth(bars)], mf.FillRule.EvenOdd)
        for k in result.keep:
            frame = frame + to_manifold(k).slice(float(z))
        loops = [np.asarray(lp, float) for lp in frame.to_polygons() if len(lp) >= 3]
        floor = style_floor(result)
        cell = max(self.cell_walls * p.min_wall_mm, PANEL_CELL_FLOORS * floor)
        panels = [lp[::-1] for lp in loops if _area(lp) < 0 and -_area(lp) > (2 * cell) ** 2]
        if not panels:
            return None
        # The members are sized for the whole load (the least-volume truss): the panels carry none of it
        # and take one even bar, the print minimum stepped up to WIDTH_STEP.
        bar = math.ceil(PANEL_BAR_WALLS * p.min_wall_mm / WIDTH_STEP) * WIDTH_STEP
        up = None if d.up_axis is None else tuple(float(v) for v in (np.eye(2)[d.up_axis] * d.up_sign))
        holes, kept = [], 0
        for panel in panels:
            cut = lattice(Face(_wire(panel)), p, kind=self.kind, cell=cell, bar_min=bar, bar_max=bar, up=up,
                          topology="voronoi", even=True)
            if cut.tool is not None:
                holes += [_polygon(h) for h in cut.tool.faces()]
                kept += cut.kept
        outer = [lp for lp in loops if _area(lp) > 0]
        body = mf.CrossSection([lp.tolist() for lp in outer], mf.FillRule.EvenOdd)
        if holes:
            body = body - mf.CrossSection.batch_boolean([mf.CrossSection([h.tolist()]) for h in holes], mf.OpType.Add)
        body = body.offset(-SLIVER_MM, mf.JoinType.Round).offset(SLIVER_MM, mf.JoinType.Round).simplify(0.05)
        out = [np.asarray(lp, float) for lp in body.to_polygons() if len(lp) >= 3]
        notes.append(f"{self.name}: {len(bars)} members as a frame, {len(holes)} cells in the "
                     f"{len(panels)} panel(s) it encloses (cell {cell:.1f} mm, bars {bar:.1f} mm: the members carry the "
                     "load, the panels none)")
        return solid_2d(d, out, result.domain, result.keep, result.avoid), notes

    def _members(self, result: TopoResult):
        """(body, notes) of the 7d look: cells cut in the optimised outline and chained along its
        slender members (a frame that encloses no panel: a post, an arm)."""
        import manifold3d as mf
        from build123d import Face, Plane, Wire
        from scipy.spatial import cKDTree

        from ...lattice_field import C_BENDING, C_STRETCH, N_BENDING, N_STRETCH, required_density
        from ...style.lattice import lattice
        from ..surface import outline_2d, solid_2d
        from .. import _stage

        d, p = result.design, result.p
        from .. import _stage

        loops, notes = outline_2d(d, result.rho)
        _stage(f"{self.name}: widening slender members")
        loops, grown = self._widen(loops, result, p)
        if grown > 0:
            notes.append(f"{self.name}: slender members widened by {2 * grown:.1f} mm to fit a row of cells "
                         "(within the design domain)")
        rim = 1.5 * p.min_wall_mm
        cell = self.cell_walls * p.min_wall_mm
        bar_min, bar_max = p.min_wall_mm, self.bar_walls * p.min_wall_mm

        # the stress per voxel (the worst case), sampled by the nearest solid voxel
        sigma, direction = result.principal()
        solid = (result.rho > 0.5) & ~d.avoid
        centres = d.grid.element_centres()[solid]
        tree = cKDTree(centres)
        mag, dirs = np.abs(sigma[solid]), direction[solid]
        strength = result.plastic.xy if d.up_axis is None else min(result.plastic.xy, result.plastic.z_printed)
        c, n = (C_STRETCH, N_STRETCH) if self.topology == "delaunay" or self.kind == "tri" else (C_BENDING, N_BENDING)

        def need(x, y):
            _, i = tree.query([x, y])
            return float(required_density(np.array([mag[i]]), strength, safety=result.target, c=c, n=n)[0])

        def field(x, y, z):
            return min(max(need(x, y) / SOLID, 0.0), 1.0)

        def toward(x, y, z):
            _, i = tree.query([x, y])
            v = dirs[i]
            return (float(v[0]), float(v[1]), 0.0)

        inner = mf.CrossSection([lp.tolist() for lp in loops], mf.FillRule.EvenOdd).offset(-rim, mf.JoinType.Round)
        holes = []
        kept = dropped = solid_cells = 0
        up = None
        if d.up_axis is not None:
            up = tuple(float(v) for v in (np.eye(2)[d.up_axis] * d.up_sign))
        parts = inner.decompose()
        for k, part in enumerate(parts):
            _stage(f"{self.name}: panel lattice, piece {k + 1} of {len(parts)}, {part.area():.0f} mm²")
            polys = [np.asarray(lp, float) for lp in part.to_polygons() if len(lp) >= 3]
            if not polys or part.area() < (2 * cell) ** 2:
                continue
            outer = max(polys, key=lambda q: abs(_area(q)))
            face = Face(_wire(outer), [_wire(q) for q in polys if q is not outer])
            cut = lattice(face, p, kind=self.kind, cell=cell, bar_min=bar_min, bar_max=bar_max, field=field,
                          up=up, direction=toward if self.stretch > 1 else None, stretch=self.stretch,
                          topology=self.topology if self.kind == "organic" else "voronoi")
            kept += cut.kept
            dropped += cut.dropped
            if cut.tool is None:
                continue
            for hole in cut.tool.faces():
                cx, cy = hole.center().X, hole.center().Y
                if need(cx, cy) > SOLID:
                    solid_cells += 1
                    continue
                holes.append(_polygon(hole))
        _stage(f"{self.name}: {len(holes)} panel cells, chaining cells along the members")
        strip_cut, strip_solid = self._along_members(loops, inner, holes, p, cell, rim, bar_min, bar_max, field, need)
        holes += strip_cut
        solid_cells += strip_solid
        _stage(f"{self.name}: cutting {len(holes)} cells")
        whole = mf.CrossSection([lp.tolist() for lp in loops], mf.FillRule.EvenOdd)

        def cut(hs):
            cs = whole
            if hs:
                cs = cs - mf.CrossSection.batch_boolean([mf.CrossSection([h.tolist()]) for h in hs], mf.OpType.Add)
            # an opening of SLIVER_MM drops the slivers left where a cell nearly meets an edge (OCCT
            # tessellates them with gaps)
            return cs.offset(-SLIVER_MM, mf.JoinType.Round).offset(SLIVER_MM, mf.JoinType.Round)

        pieces = len(cut([]).decompose())
        body_cs = cut(holes)
        if len(body_cs.decompose()) > pieces:
            # cells that meet cut the body apart (a loose island carries nothing, and FEA cannot solve it):
            # keep each cell only if the body stays in one piece
            kept = []
            for h in holes:
                if len(cut(kept + [h]).decompose()) <= pieces:
                    kept.append(h)
            notes.append(f"{self.name}: {len(holes) - len(kept)} cells left out, they cut the body apart")
            holes = kept
            body_cs = cut(holes)
        body_cs = body_cs.simplify(0.05)                             # as for the plain outline
        out = [np.asarray(lp, float) for lp in body_cs.to_polygons() if len(lp) >= 3]
        notes.append(f"{self.name}: {len(holes)} lattice cells cut in the optimised outline ({len(strip_cut)} of them "
                     f"chained along its slender members), {solid_cells} left solid "
                     f"where the stress needs more than {SOLID:.0%} density, {dropped} dropped at edges "
                     f"(cell {cell:.1f} mm, bars {bar_min:.1f}-{bar_max:.1f} mm, Gibson-Ashby UNVERIFIED for prints)")
        _stage(f"{self.name}: extruding the outline ({sum(len(q) for q in out)} points in {len(out)} loops)")
        return solid_2d(d, out, result.domain, result.keep, result.avoid), notes


    @staticmethod
    def _widen(loops, result: TopoResult, p):
        """The outline grown so its typical member fits one row of chained cells, cut to the design
        domain's section (a member on the domain's edge grows inwards only, so up to WIDEN_ROUNDS rounds).
        Returns (loops, the total growth per side in mm, 0 when none was needed)."""
        import manifold3d as mf

        from ..domain import to_manifold
        from .axis import branches

        need = STRIP_CELL_WALLS * p.min_wall_mm + 3 * p.min_wall_mm        # a cell, a border each side
        z = 0.5 * (result.design.z_range[0] + result.design.z_range[1])
        section = to_manifold(result.domain).slice(float(z))
        total = 0.0
        from .. import _stage

        for rnd in range(WIDEN_ROUNDS):
            found = [(c, w) for c, w in branches(loops, min_length=need)]
            _stage(f"widening round {rnd + 1}: {len(found)} members")
            if not found:
                break
            lengths = np.array([float(np.linalg.norm(np.diff(c, axis=0), axis=1).sum()) for c, _ in found])
            typical = float(np.average([np.median(w) for _, w in found], weights=lengths))
            grow = max(0.0, min((need - typical) / 2, need / 2))
            if grow <= 0.05:
                break
            cs = mf.CrossSection([lp.tolist() for lp in loops], mf.FillRule.EvenOdd).offset(grow, mf.JoinType.Round)
            loops = [np.asarray(lp, float) for lp in (cs ^ section).to_polygons() if len(lp) >= 3]
            total += grow
        return loops, total

    def _along_members(self, loops, inner, panel_holes, p, cell, rim, bar_min, bar_max, field, need):
        """Cells chained along the outline's members (cadlib.style.strip), where the panel lattice found
        no room: a slender post or arm. Cells overlapping the panel's holes, reaching past the rim or
        needing more than SOLID density are left out; each member's ends (its joints) stay solid.
        Returns (hole polygons, cells left solid)."""
        import manifold3d as mf
        from build123d import Plane

        from ...style import log
        from ...style.strip import strip_lattice
        from .axis import branches

        kind = "hex" if self.kind == "hex" else "organic"
        taken = None
        if panel_holes:
            taken = mf.CrossSection.batch_boolean([mf.CrossSection([h.tolist()]) for h in panel_holes],
                                                  mf.OpType.Add).offset(bar_min, mf.JoinType.Round)
        before = len(log._notes)
        cut, solid = [], 0
        border = p.min_wall_mm
        inner = mf.CrossSection([lp.tolist() for lp in loops], mf.FillRule.EvenOdd).offset(
            -(border - 0.05), mf.JoinType.Round)                 # the chained cells keep a one-wall border
        from .. import _stage

        members = branches(loops, min_length=3 * STRIP_CELL_WALLS * p.min_wall_mm)
        for k, (centre, widths) in enumerate(members):
            _stage(f"member {k + 1} of {len(members)}: {len(centre)} points, {float(np.median(widths)):.1f} mm wide")
            # a cell that fits the member: one row across a slender one, the panel's cell in a wide one
            fit = min(cell, max(STRIP_CELL_WALLS * p.min_wall_mm, float(np.median(widths)) - 2 * border))
            if widths.max() < STRIP_CELL_WALLS * p.min_wall_mm + 2 * border:
                continue
            try:
                res = strip_lattice([tuple(q) for q in centre], list(widths), p, kind=kind, border=border, cell=fit,
                                    bar_min=bar_min, bar_max=max(bar_min, min(bar_max, fit / 3)), field=field,
                                    skip=(fit, fit), plane=Plane.XY)
            except ValueError:
                continue
            if res.tool is None:
                continue
            for hole in res.tool.faces():
                poly = _polygon(hole)
                cs = mf.CrossSection([poly.tolist()])
                if abs((cs - inner).area()) > 1e-3 * cs.area():
                    continue                                    # past the rim
                if taken is not None and (cs ^ taken).area() > 1e-6:
                    continue                                    # the panel lattice is there already
                if need(hole.center().X, hole.center().Y) > SOLID:
                    solid += 1
                    continue
                cut.append(poly)
                grown = cs.offset(bar_min, mf.JoinType.Round)
                taken = grown if taken is None else taken + grown
        del log._notes[before:]                                 # its per-member notes would flood the report
        return cut, solid


def _area(q: np.ndarray) -> float:
    return 0.5 * float(np.sum(q[:, 0] * np.roll(q[:, 1], -1) - np.roll(q[:, 0], -1) * q[:, 1]))


def _wire(q: np.ndarray):
    from build123d import Wire

    return Wire.make_polygon([(float(x), float(y), 0.0) for x, y in q], close=True)


def _polygon(face) -> np.ndarray:
    """A hole face's outer boundary as a counter-clockwise X-Y polygon."""
    pts = []
    for edge in face.outer_wire().edges():
        n = 1 if edge.geom_type.name == "LINE" else max(6, math.ceil(edge.length / EDGE_MM))
        pts += [tuple(edge.position_at(i / n))[:2] for i in range(n)]
    q = np.asarray(pts, float)
    return q if _area(q) > 0 else q[::-1]


# --- 3D: a graded gyroid inside the envelope ---------------------------------------------------------

GYROID_CELL_WALLS = 10.0    # gyroid period / min_wall
SKIN = 0.3                  # a skin this far in from the envelope's surface (density units over its level)
WINDOW = 1.1                # the skin opens where |g| exceeds this: a window into every channel
SMOOTH = 0.05               # smooth minimum and maximum: sharp ones crease the field and pinch the mesh


def _smin(a: float, b: float, k: float = SMOOTH) -> float:
    m = min(a, b)
    return m - k * math.log1p(math.exp(-abs(a - b) / k))


def _smax(a: float, b: float, k: float = SMOOTH) -> float:
    return -_smin(-a, -b, k)


def gyroid(result: TopoResult, target_factor: float):
    """The envelope's 3D mesh filled with a gyroid sheet inside a skin that holds the sheets together
    (cut at the envelope alone, they fell apart into dozens of pieces) and opens a window into every
    channel (a closed skin would hide the gyroid and seal its channels), the sheet's thickness graded by
    the stress (Gibson-Ashby, stretch-dominated: a sheet carries in-plane) and solid
    where the stress needs more than SOLID density. Mesh output, no STEP."""
    from scipy import ndimage

    from ...lattice_field import C_STRETCH, N_STRETCH, required_density
    from ..surface import mesh_3d

    d, p = result.design, result.p
    period = GYROID_CELL_WALLS * p.min_wall_mm
    k = 2 * math.pi / period
    t_min = 1.1 * k * p.min_wall_mm                      # a sheet of two walls: thickness ≈ 2t / (k·|∇g|), |∇g| ≈ 1.1
    t_max = 1.0                                          # past this the channels narrow fast (|g| peaks at 1.5)
    sigma, _ = result.principal()
    solid = (result.rho > 0.5) & ~d.avoid
    strength = result.plastic.xy if d.up_axis is None else min(result.plastic.xy, result.plastic.z_printed)
    need = required_density(np.abs(sigma), strength, safety=result.target / target_factor, c=C_STRETCH, n=N_STRETCH)
    thick = np.where(need > SOLID, 3.0, np.clip(1.5 * need, t_min, t_max))
    # a smooth thickness field: a jump between voxels leaves zero-thickness fins that pinch the mesh
    t_grid = thick.reshape(d.grid.shape)
    _, idx = ndimage.distance_transform_edt(~solid.reshape(d.grid.shape), return_indices=True)
    t_grid = ndimage.gaussian_filter(t_grid[tuple(idx)], 1.0, mode="nearest")
    nx, ny, nz = t_grid.shape
    flat = t_grid.ravel().tolist()
    h = d.grid.h
    ox, oy, oz = (float(v) + h / 2 for v in d.grid.origin)
    sin, cos = math.sin, math.cos

    def t_at(x, y, z):
        fx = min(max((x - ox) / h, 0.0), nx - 1.001)
        fy = min(max((y - oy) / h, 0.0), ny - 1.001)
        fz = min(max((z - oz) / h, 0.0), nz - 1.001)
        i, j, k_ = int(fx), int(fy), int(fz)
        tx, ty, tz = fx - i, fy - j, fz - k_
        b = (i * ny + j) * nz + k_
        c00 = flat[b] * (1 - tz) + flat[b + 1] * tz
        c01 = flat[b + nz] * (1 - tz) + flat[b + nz + 1] * tz
        b2 = b + ny * nz
        c10 = flat[b2] * (1 - tz) + flat[b2 + 1] * tz
        c11 = flat[b2 + nz] * (1 - tz) + flat[b2 + nz + 1] * tz
        return (c00 * (1 - ty) + c01 * ty) * (1 - tx) + (c10 * (1 - ty) + c11 * ty) * tx

    def infill(x, y, z, e):
        if e <= 0:
            return e
        g = sin(k * x) * cos(k * y) + sin(k * y) * cos(k * z) + sin(k * z) * cos(k * x)
        # the sheet, or a skin near the surface (it holds the sheets together) with a window at every
        # channel's core, where |g| is near its peak
        ag = math.sqrt(g * g + SMOOTH * SMOOTH)          # a smooth |g|: no crease along the sheet's middle
        return _smin(e, _smax(t_at(x, y, z) - ag, _smin(SKIN - e, WINDOW - ag)))

    need = need[solid]
    mesh, notes = mesh_3d(d, result.rho, result.domain, result.keep, result.avoid, infill=infill)
    solid_share = float((need > SOLID).mean()) if len(need) else 0.0
    notes.append(f"parametric: a gyroid of {period:.0f} mm cells inside the optimised envelope, sheets graded by the "
                 f"stress, solid where it needs more than {SOLID:.0%} density ({100 * solid_share:.0f}% of the "
                 f"envelope's voxels), a skin with a window into every channel (Gibson-Ashby UNVERIFIED for prints)")
    return mesh, notes

