"""Skins (roadmap 7d): the dialects drawn over the load-driven shape.

The optimiser (cadlib.topology) decides where the material goes and how much; a skin decides what it
looks like. `tp.styled(style, ...)` runs the optimiser like `tp.optimize` and hands the skin a
TopoResult: the cleaned density on the grid, the design (grid, keep, avoid, loads, supports), the
inputs, and the voxel stress per load case on request. The skin returns (body, notes). In `--topo` the
P2 FEA checks the skinned body, so a skin weaker than the raw shape gets more material.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class TopoResult:
    design: object                  # cadlib.topology.domain.Design
    rho: np.ndarray                 # the physical density per voxel
    domain: object
    keep: list
    avoid: list
    planar: bool
    p: object                       # the printer profile
    young: float
    nu: float
    plastic: object                 # cadlib.loads.Plastic
    target: float                   # the safety factor the volume was sized to
    loads: list                     # cadlib.loads Load, weighted by class (force over k_duration), optimiser frame
    support: object                 # cadlib.loads Support
    skin: object = None
    _stress: list | None = field(default=None, repr=False)

    def stresses(self) -> list[np.ndarray]:
        """Per load case, the voxel stress tensors (voxels, 3, 3) in MPa of solid material, from one
        solve of the density on its grid (the class-weighted forces, as sized)."""
        if self._stress is None:
            from ..fem import E_MIN, Solver
            from ..simp import PENALTY, to_tensor

            d = self.design
            solver = Solver(d.grid, self.nu, d.fixed, thickness=d.thickness, springs=d.springs)
            e = self.young * (E_MIN + (1 - E_MIN) * self.rho ** PENALTY)
            solver.update(e)
            full = np.full(d.grid.n_elements, self.young)
            out = []
            for f in d.forces:
                u, _ = solver.solve(f)
                out.append(to_tensor(solver.element_stress(u, full, self.nu), d.dim))
            self._stress = out
        return self._stress

    def principal(self) -> tuple[np.ndarray, np.ndarray]:
        """(the in-plane principal stress of the larger magnitude, MPa, signed: + tension, − compression;
        its direction (voxels, dim)), over the load cases: per voxel the case with the largest |σ|."""
        best_s = np.zeros(self.design.grid.n_elements)
        best_d = np.zeros((self.design.grid.n_elements, self.design.dim))
        for t in self.stresses():
            sub = t[:, : self.design.dim, : self.design.dim]
            w, v = np.linalg.eigh(sub)
            pick = np.argmax(np.abs(w), axis=1)
            idx = np.arange(len(w))
            s = w[idx, pick]
            d = v[idx, :, pick]
            better = np.abs(s) > np.abs(best_s)
            best_s[better] = s[better]
            best_d[better] = d[better]
        return best_s, best_d


class Skin:
    """A skin: `__call__(result) -> (body, notes)`. `target_factor` raises the safety the envelope is
    sized to (a lattice keeps only a share of the solid's strength)."""

    name = "plain"
    target_factor = 1.0

    def __call__(self, result: TopoResult):
        from .. import _body

        return _body(result.design, result.rho, result.domain, result.keep, result.avoid, result.planar)


def skin_for(style: str) -> Skin:
    style = style.lower()
    if style == "plain":
        from .hitech import Smooth

        return Smooth()
    if style == "hitech":
        from .hitech import Hitech

        return Hitech()
    if style == "hitech-warren":
        from .hitech import Warren

        return Warren()
    if style in ("parametric", "biomech"):
        from .lattice import LatticeSkin

        return LatticeSkin(style)
    if style in ("gaudi", "gaudi-arches"):
        from .gaudi import Gaudi

        return Gaudi(ties=style == "gaudi")
    known = ("plain", "hitech", "hitech-warren", "parametric", "biomech", "gaudi", "gaudi-arches")
    raise ValueError(f"skin {style!r}: one of {', '.join(known)}")
