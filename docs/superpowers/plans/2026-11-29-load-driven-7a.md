# Load-driven Structure, Part 1 (roadmap phase 7a) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan
> task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** better strength inputs for the load check, an FEA core that runs on request, bending
coupons to calibrate it at home, then the first two load-driven dialects (gaudi, hitech).

**Architecture:** the strength inputs extend `cadlib/loads.py` and `printer.toml`. A new
`cadlib/fea.py` (optional uv group `fea`: scikit-fem, pyamg, pytetwild) meshes the part, solves P2
linear elasticity and reports a stress percentile per direction with caching; `build --fea` runs it.
`cadlib/coupon.py` gets a `bend` feature. Checkpoint 2 adds `cadlib/structure/` (ground structure,
force density, the translator interface) and wires gaudi and hitech to it.

**Tech Stack:** Python, build123d, trimesh, numpy/scipy (`linprog` HiGHS), scikit-fem, pyamg,
pytetwild, pytest, uv.

**Spec:** the roadmap's "7a and 7b" entry and
`docs/superpowers/specs/2026-11-29-load-driven-structure-research.md` (checked maths, toolchain,
section 10 priorities and the bending-coupon plan, approved by the owner).

## Global Constraints

- P2 tetrahedra only (`ElementTetP2`); P1 understates bending by 20–45%.
- The `fea` group is optional: without it a `--fea` build says so with an INFO, a plain build and
  `build --all` never run FEA.
- Ground structure and force density are our own code from the papers, cited; the 2019 script is
  not copied.
- Unverified factors (`k_duration` held 0.3, `k_z_asprinted`) are marked so in `printer.toml` until
  the bending coupons replace them.
- `cadlib/style/` dialects stay unchanged until checkpoint 2; parametric and biomech stay as they
  are (7b).
- English in code and docs. Commit only on the owner's word.

## Checkpoint 1: strength inputs, bending coupons, FEA core (about 3 days)

### Task 1: Load classes

- `LOADS` entries take `"class": "short" | "repeated" | "held" | "cyclic"` (`"cycles": N` for
  cyclic). `k_duration` from `[loads.duration]`: 1.0, 1.0, 0.3 (unverified), cyclic 10⁶ cycles 0.1
  for PLA, 0.2 for others, Basquin between 1 and 10⁶. `"held": True` stays as a synonym of
  `"class": "held"`. The worst class on the checked section sets the allowable. The Creep line stays
  for PLA under held loads.
- Tests: each class's factor, Basquin at 10³ and 10⁶, unknown class refused, `held` synonym.

### Task 2: Plastic data

- `printer.toml` per plastic: `tds_edition`, `k_z_asprinted` (0.75 default, ABS/ASA 0.75 × 0.65
  without a closed chamber, unverified until series B), `young_mpa` and `poisson` with sources.
  The Z strength used = `tensile_z_mpa × k_z_asprinted`. Check the PETG edition (51/35 vs 48/39).
- Tests: values load, Z allowable uses the factor, a missing value is reported.

### Task 3: Bending coupon (`uv run cad.py coupon bend`)

- Series A (bar lying), B (bar standing), C (solid lying) as separate bodies; 10 × 4 mm section by
  default, 64 mm span marks, a loop at mid-span for the bucket's hook, the predicted break load per
  coupon from the current data in the "Reading it" text (F = 4·σ·Z / L), and how to compute k
  (series minimum or mean − 2s). Series D and E are reading instructions (deflection under 20–30%,
  weighing), not geometry.
- Tests: section and span, predicted loads, lying/standing orientation on the bed, `cad.py coupon
  bend` exits 0.

### Task 4: Euler buckling in the beam estimate

- A compressed beam (axial N toward the support) with slenderness λ > 25: N_cr = π²EI/(KL)², K = 2
  for a cantilever, 1 for two supports; a FAIL below 1, WARN below the safety factor.
- Tests: a slender strut buckles before it breaks, a stocky one does not.

### Task 5: FEA core (`cadlib/fea.py`, group `fea`)

- `uv add --group fea scikit-fem pyamg pytetwild`.
- Mesh from the part's STL (pytetwild), P2 elasticity with `young_mpa` / `poisson`, supports and loads
  from `SUPPORT` / `LOADS` (a clamped face band at the held side, a load spread on a small patch),
  AMG-CG with rigid-body modes, nodal stress by projection, von Mises and principal values.
- The check: in-plane principal stresses against the XY strength, the stress normal to the layers
  (from `PRINT_DOWN`) against the Z strength; a high percentile (p99.5) outside a band around the
  clamp and the load patch and outside unfilleted concave edges; two mesh sizes, the spread in the
  report.
- Cached in `out/<name>.fea.json` by a hash of the mesh, loads, support, material and settings.
- `build --fea` adds "FEA" lines; without the group an INFO.
- Tests (small meshes): a TetP2 cantilever within 3% of Timoshenko; a clamped bar's percentile
  stress within 10% of the beam estimate; the cache is hit the second time; no group → INFO.

### Task 6: Concave edges

- A check on the B-rep: concave edges without a fillet or with a fillet under 0.5 × the local
  thickness get a WARN with their position; the FEA excludes a band around them.
- Tests: an L block with a sharp inside corner warns, the same with a fillet does not.

### Task 7: Shell + infill

- The shell from the print goal (`wall_loops × line width`, top/bottom layers × layer height) and
  infill as a lower E and strength (from density, marked unverified until series C), used by the
  beam estimate (section split into shell and core) and by the FEA (two materials by distance from
  the surface).
- Tests: a solid section equals the old result; a 15% infill bar is weaker by the expected amount.

Checkpoint 1 ends with `pytest`, `build --all` green, a fresh review and a report to the owner.

## Checkpoint 2: gaudi and hitech load-driven (about 2 days)

### Task 8: Ground structure (`cadlib/structure/truss.py`)

- LP with `linprog(highs)`, member adding by the dual check, joint cost, unequal σt/σc, gcd filter,
  domain filter, mechanism check, buckling resize of struts, minimum bar two lines.
- Tests: Michell two-bar V = 2PL/σ exactly; unequal strengths V = 2PL/√(σt σc) on a fine grid.

### Task 9: Force density (`cadlib/structure/funicular.py`)

- Schek's linear solve, the moment analogy for vertical loads, iteration for self-weight.
- Tests: third-point loads (y = −1, forces √2 and 1); catenary sag 0.5430806; parabola f = wL²/8H.

### Task 10: Translator interface and the two dialects

- `structure.layout(archetype, loads, support, material) -> members` (lines with forces); hitech
  turns members into its bars and gussets, gaudi into its arch with the section following the force.
  `build --fea` re-checks the styled part; the archetype's `Tunable`s are adjusted once or twice.
- Tests: a hitech bracket under a tip load gets the two-bar layout; a gaudi bracket's arch follows
  the thrust line within a tolerance; the FEA check passes.

Checkpoint 2 ends green, reviewed, reported.

## Owner's answers (2026-11-29)

1. A load without `"class"`: the plan's call. It stays `short`, so the existing parts keep building,
   and the report says "class short assumed" with an INFO so the default is visible.
2. `k_T`: not in 7a. The HDT check stays until series H.
3. Bending coupons: PETG first. The coupon command takes `--material`, PLA follows later.
