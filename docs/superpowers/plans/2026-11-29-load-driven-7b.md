# Load-driven Structure, Part 2 (roadmap phase 7b) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan
> task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the parametric and biomech lattices graded by the part's real stress field: denser cells
and thicker bars where the stress is high (parametric), organic cells that also stretch along the
principal stress so their bars read as tendons on the load path (biomech).

**Architecture:** `cadlib/fea.py` gains a stress *field*, not only a check: the FEA of the solid
envelope (the web filled), sampled anywhere by inverse-distance weighting of the nearest nodes,
with the in-plane principal direction, cached in `out/fea-cache/`. `cadlib/lattice_field.py` turns
stress into the lattice's 0..1 field by strength-matched density (Gibson-Ashby, research note
section 8). `cadlib/style/lattice.py` gains an optional `direction` field: organic holes narrow
across it, so the bars between them run along the load path. Checkpoint 2 wires both into the
cantilever's parametric and biomech builders behind `cantilever_for_load`.

**Tech Stack:** Python, numpy/scipy (cKDTree), scikit-fem through `cadlib.fea` (group `fea`),
build123d, pytest.

**Spec:** the roadmap's "7a and 7b" entry and
`docs/superpowers/specs/2026-11-29-load-driven-structure-research.md` section 8.

## Global Constraints

- The FEA stays optional and on request: without the `fea` group or without a load-driven call,
  every lattice builds exactly as today (same seeds, same holes).
- Untouched until the look session's branch (claude/look-load-driven-98b7bf) is merged:
  `cadlib/structure/truss.py`, `cadlib/structure/layout.py`, `cadlib/style/archetypes/cantilever.py`,
  `parts/example-styles/model.py`, `tests/test_structure.py`, `tests/test_style_driven.py` and its
  one-liners in README, CLAUDE.md and the skill. Checkpoint 2 starts from main after that merge.
- The look session's lessons hold here too: shape comes from real load cases (a shelf loaded at
  1/3, 2/3 and the tip, one at a time), printed bars are priced at least at their minimum width,
  clipped honeycomb is a mechanism (biomech goes over a triangulated base), and for OCCT: acute
  corners under 40° are filled out to a 4-wall gap, degenerate triangles are skipped before a fuse,
  voids under 6 × 6 min_walls are filled.
- Gibson-Ashby constants stay marked unverified until the bend coupon's series C.
- English in code and docs. Commit only on the owner's own word.

## Checkpoint 1: the field (no archetype changes)

### Task 1: Stress field from FEA (`cadlib/fea.py`)

- `stress_field(mesh, declared, material, print_down, *, cache_dir, edge_fac=None) -> StressField`
  solves once (the fine mesh edge of `[fea]`), keeps the nodes, the layer-plane principal stress
  magnitude, the stress normal to the layers, von Mises and the in-plane principal direction.
- `StressField.sample(points (k, 3)) -> (in_plane, normal, direction (k, 3))`: inverse-distance
  weights of the 8 nearest nodes; directions averaged with a sign fix (±d is one direction).
- Cached as `.npz` by the same key as the check (mesh, loads, plastic, settings).
- Tests: a clamped bar's field peaks at the root's top and bottom fibres and its direction runs
  along the bar; the cache is hit the second time; without the group a clear error.

### Task 2: Strength-matched density (`cadlib/lattice_field.py`)

- `density(stress, strength, *, safety, kind) -> ρ/ρs` from σ/σs = C (ρ/ρs)^n: bending-dominated
  cells (organic, hex in bending) C 0.3, n 1.5; clamped to `[rho_min, rho_max]`.
- `lattice_field(sampler, ...) -> Field`: maps ρ linearly onto the lattice's 0..1 (0 = sparsest).
- Tests: the exact inversion at a few values; clamping; monotonic.

### Task 3: Organic cells along a direction (`cadlib/style/lattice.py`)

- `lattice(..., direction=None, stretch=1.0)`: with a direction field (world vector per point),
  each organic hole is narrowed across that direction by `stretch` about its centre. Holes only
  shrink, so bars never fall below bar_min and holes never overlap; the 45° peak for upright
  printing is applied after.
- Tests: holes' long axis follows a constant direction; `direction=None` gives byte-identical
  holes to today; bars ≥ bar_min.

### Task 3b: Load cases (`cadlib/loads.py`, `cadlib/fea.py`)

- A `LOADS` entry may name a `"case"`: entries with a case act only in it, entries without one in
  every case. The beam estimate and the FEA check take the worst case and say which; the stress
  field for a lattice is the envelope (the largest stress over the cases, the direction of the case
  that gives it).
- Tests: a shelf with three cases fails on the tip case only; entries without a case join every
  case; no cases behaves as today; the envelope field is the per-point maximum.

### Task 3c: Organic cells over a triangulated base (`cadlib/style/lattice.py`)

- `lattice(kind="organic", topology="delaunay")`: the holes are the rounded Delaunay triangles of
  the seeds instead of their Voronoi cells, so the bars form a triangulated, stretch-dominated web
  (a clipped Voronoi or honeycomb is a mechanism in bending). Grading, the direction narrowing and
  the 45° peaks work the same. `lattice_field` gains the stretch-dominated constants (C 1/3, n 1).
- Tests: every hole has three corners; neighbouring holes leave bars ≥ bar_min; the default stays
  Voronoi and unchanged.

## Checkpoint 2: the cantilever (after the look session's branch is merged)

### Task 4: Load-driven parametric and biomech brackets

- On the look session's shelf cases and LP forces: biomech cells graded by the envelope stress over
  the triangulated base, lattice members that carry nothing trimmed to the minimum width, the shelf
  cases checked by the beam estimate (it reads the tip case only today) and by the FEA.
- `cantilever_for_load` accepts parametric and biomech: build the elevation with the web solid,
  run `stress_field` on it (cached), then cut the lattice with `lattice_field` (and the direction
  for biomech, stretch 1.6), finish as today. Without the `fea` group: a clear error naming
  `uv sync --group fea`.
- `build --fea` re-checks the cut part; root_t / bar_max Tunables adjusted once or twice.
- Tests: bars thickest and cells finest where the FEA stress peaks; biomech holes along the
  principal direction; the FEA check passes; a build without the group says so.

### Task 5: Docs

- README, CLAUDE.md, the skill: what load-driven parametric and biomech do, the `fea` group.

## Open questions for the owner

1. The stretch of biomech cells along the stress (1.6 planned): a visible tendon look or a subtle
   one?
2. Parametric's hex: grade only the bars (today), or also the cell size like organic?
