# Load-driven structure (phase 7a): research and checked maths

Date: 2026-11-29. Status: preparation before the 7a plan. No code yet.

The roadmap entry (`plans/2026-11-28-feature-roadmap.md`, "7a and 7b") stays the scope. This note
records what was checked, what can be reused and what changes the plan. Check scripts are kept in
`.superpowers/fea7a/` (ignored): `fea_cantilever.py`, `ground_structure.py`, `fea_bracket.py`.

## 1. Toolchain (checked on this PC, Windows, Python 3.12, uv)

| Package | Version | Licence | Role |
|---|---|---|---|
| scikit-fem | 12.0.2 | BSD-3 | FEA (pure Python, numpy + scipy) |
| pyamg | 5.4.1 | MIT | AMG preconditioner for CG |
| pytetwild | 0.4.2 | MPL-2.0 | tet meshing from the STL (fTetWild), robust on imperfect meshes |
| pyvista (+ vtk) | dependency of pytetwild | MIT / BSD | pulled in by pytetwild's import, ~50 MB |

- All four go into an optional uv group `fea` (like `viewer`). The workshop server never installs it,
  a build without the group skips the FEA lines with an INFO, never a FAIL.
- Rejected:
  - TetGen, through `tetgen` or `meshpy`: AGPL.
  - gmsh: GPL with an exception that covers only Netgen, METIS, OCC and ParaView. It is the only
    route from STEP straight to tets, so keep it as a possible separate optional group later, not now.
  - pypardiso: needs `mkl`, a proprietary 176 MB wheel.
  - SfePy: no Windows wheels.
  - FEniCSx: no PETSc on Windows.
  - wildmeshing 2.0: a month old.
- scikit-fem has no built-in von Mises. The stress comes from `sym_grad(interpolate(u))`, is projected to P1,
  then von Mises and `numpy.linalg.eigh` per node give the principal values and directions.
  `basis.probes(x)` / `interpolator` sample the field at any point, so the lattice `field(x, y, z)`
  hook of `cadlib.style.lattice` takes it unchanged.
- No pip package traces principal stress lines (3D-TSV is MATLAB/C++). We write a small RK2
  tracer over `interpolator`, aligning the eigenvector sign at each step.

## 2. FEA accuracy: P2 tetrahedra only

Cantilever 100 × 10 × 10 mm, E 3500 MPa, ν 0.35, 10 N at the tip. Beam theory: Timoshenko
deflection 1.1519 mm (Cowper κ), bending stress at L/4 4.50 MPa.

| Element | DOF | Tip deflection | σxx at L/4 |
|---|---|---|---|
| TetP1, 2 across | 567 | 0.47 | 0.54 |
| TetP1, 4 across | 3075 | 0.76 | 0.82 |
| TetP2, 1 across | 567 | 0.965 | 0.988 |
| TetP2, 2 across | 3075 | 0.984 | 1.005 |
| TetP2, 3 across | 8967 | 0.988 | 0.998 |

Values are shares of the beam-theory figure. Linear tets lock in bending: they understate the stress
by 20–45% at practical mesh sizes, the unsafe direction. **Use `ElementTetP2` only.** The test
"TetP2 cantilever within 3% of Timoshenko" goes into the suite (scikit-fem's own ex59 is the same
check).

Voxels as a fallback: linear hexes shear-lock as well, and the staircase gives stress spikes
exactly at the surface where bending peaks. Rejected.

## 3. End-to-end check on a styled part

`parts/example-styles` in biomech, 3 kg held at the tip eye, plate back clamped:

- pytetwild mesh: about 35–38 k tets, 40 s. Assembly takes 72 s and AMG-CG 140–155 s, for about
  180–190 k DOF.
- Von Mises away from the clamp and the load: peak 5.3–6.0 MPa at the neck before the tip eye
  (x ≈ 100), p99 2.1–2.3 MPa. The phase 7 beam estimate gave 4.5 MPa: FEA is 15–30% higher at the
  neck, the stress raiser the beam estimate leaves out. That is consistent and expected.
- **The peak moved by 13% between the two mesh sizes**, so the mesh is not converged at the peak.
  The plan needs a local refinement or a convergence check (two meshes, the report says how far
  apart they are) and reports a high percentile rather than the single max. Point loads and clamps
  give singular peaks, so a band around them is excluded.
- **Time: about 4–5 minutes per FEA.** With the plan's "tune and re-check once or twice", one
  styled build is 10–15 minutes. Consequences for the plan:
  - FEA runs on request, with `build --fea`, not in a plain `build` or in `build --all`.
  - Results are cached by a hash of the mesh, the loads and the material, in `out/`.
  - Tests use small meshes: a beam, not a full bracket.
  - Speed-ups to try:
    - assemble once per mesh;
    - a coarser mesh for the tuning passes, the fine one for the final check;
    - pass the rigid-body modes to AMG as `B`.

## 4. Ground-structure truss layout (hitech)

LP, plastic design (Dorn, Gomory, Greenberg 1964; Gilbert, Tyas 2003; He, Gilbert, Song 2019):

    min  Σ lᵢ (q⁺ᵢ/σt + q⁻ᵢ/σc)     s.t.  B (q⁺ − q⁻) = f,   q⁺, q⁻ ≥ 0
    aᵢ = q⁺ᵢ/σt + q⁻ᵢ/σc  (for several load cases: max over cases)

- Solved with `scipy.optimize.linprog(method="highs")`, no new dependency. The duals are in
  `res.eqlin.marginals`, and they drive the member-adding loop.
- Member adding: start from short bars, add the bars that violate the dual check
  `max(σt Bᵢᵀu, −σc Bᵢᵀu) / lᵢ ≤ 1`, and repeat until none do. The result then equals the full LP.
- Joint cost: add a length s to every bar. About one grid unit removes the swarm of short bars.
- **Licence:** the 2019 paper's Python script says "the authors reserve all rights". We do not
  copy it. We write our own code from the published equations and cite the paper in the module
  docstring.

Checked exactly (scripts in `.superpowers/fea7a/`):

- **Michell two-bar.** Load P at distance L from a supported wall, σt = σc = σ. The optimum is
  V = 2PL/σ, two bars at ±45°. The LP gives 2.00000 on 15, 45 and 153-node grids, in under
  0.25 s.
- **Unequal strengths** (derived here, confirmed numerically for σt/σc = 0.3, 0.5, 0.7, 2.5):
  - V = 2PL/√(σt σc).
  - The tension bar's slope is √(σt/σc) and the compression bar's is its inverse.
  - On a coarse grid the LP gave 2.926 against 2.828: the optimal angles are off the grid. So the
    grid must be fine enough, or nodes must be added along the optimal directions.
  - This is the anisotropy case: the weaker direction across the layers lowers σt or σc for the
    bars that run across them.
- Pitfalls to handle in code:
  - Overlapping collinear bars: on a grid, keep only bars with gcd(|dx|, |dy|) = 1, and merge
    collinear chains before building the geometry.
  - Bars outside a non-convex domain are dropped.
  - Compression bars need a buckling check, Euler N_cr = π²EI/(KL)² with K = 1 for a strut and
    2 for a free end. The member is sized up after the LP, or σc is lowered per member and the LP
    is solved again.
  - Filtering tiny bars can leave a mechanism. Rebuild B on the kept bars and check that
    Bq = f is solvable. If it is not, solve the LP again on the kept bars.
  - Printed joints are rigid, not pins: fillet the nodes and let the FEA re-check them.
  - The minimum bar is two lines wide (`p.min_wall_mm`).

## 5. Funicular line (gaudi)

- Moment analogy for vertical loads: y(x) = y_AB(x) − M₀(x)/H, where M₀ is the simple-beam moment.
  H is chosen so the line passes through a required point, and the segment force is H/cos θ.
- For a bracket, start at the load tip with the tie or strut vector. Each segment force is that
  vector plus the loads passed, and the free scalar is fixed by making the line end at the wall.
  The condition is linear in H.
- A single tip load gives a straight strut plus a tie, the same as the two-bar case above.
- Force density (Schek 1974): CᵀQC x = p − CᵀQC_f x_f, linear for fixed q. We write it
  ourselves, about 100 lines. compas_fd is MIT but drags in all of `compas` for a 10-line solve.
- Exact tests:
  - Two loads W at the third points of span L, thrust H: sag W·(L/3)/H. With nodes 0..3,
    q = 1 and loads −1, y₁ = y₂ = −1, end segment force √2, middle segment force 1.
  - Catenary y = a(cosh(x/a) − 1), a = H/w. For a = 1 and L = 2, the sag is cosh 1 − 1 = 0.5430806.
  - Parabola, for load per horizontal length: f = wL²/(8H).
- When the section follows the force, self-weight is not uniform, so the line is not an exact
  catenary. Iterate.

## 6. Section, buckling, safety factor

- Combined stress σ = N/A ± Mc/I: for a rectangle N/(bh) ± 6M/(bh²), for a circle
  4N/(πd²) ± 32M/(πd³). An eccentricity e from the thrust line gives M = N·e.
- No standard gives a safety factor for FDM. We keep the phase 7 targets: WARN below ×3, FAIL below ×1,
  with the Z strength for loads across the layers.

## 7. Material data

- `printer.toml` already has `tensile_xy_mpa` and `tensile_z_mpa` from the Bambu data sheets. They
  come from annealed ideal specimens.
- Published Z/XY ratios for real prints:
  - PLA: 0.25–0.9.
  - PETG: 0.5 (Amza 2021, upright 15.3 against flat 31.3 MPa) to 0.8.
- So the `tensile` coupon in 7a matters. Until it is printed, a conservative Z/XY default of 0.5
  is safer than the data sheet's ratio.
- FEA needs E and ν, which are not in `printer.toml` yet:
  - PLA Basic: E 2680 MPa in XY, 2160 in Z (Bambu TDS).
  - PETG: about 1600–2000 MPa.
  - ν about 0.35 for both.
- Isotropic linear FEA with the lower E (the Z value) is conservative for stiffness. The strength
  check keeps the per-direction value, as phase 7 does.

## 8. Stress-graded lattices (7b, recorded now)

- Gibson-Ashby relations (Ashby 2006):
  - bending-dominated cells (Voronoi-like, biomech): E/Es ≈ (ρ/ρs)², σ/σs ≈ 0.3 (ρ/ρs)^1.5;
  - stretch-dominated cells: E/Es ≈ (ρ/ρs)/3, σ/σs ≈ (ρ/ρs)/3.
- Strength-matched density: ρ/ρs = (SF · σ_local / (C σs))^(1/n), clamped to [ρmin, ρmax].
- Cells are aligned with the principal directions from `eigh`.

## 9. Changes this suggests to the 7a plan

1. Use P2 tets only. The first test checks a cantilever against Timoshenko.
2. FEA runs on request (`build --fea`), is cached by hash, and needs the optional uv group `fea`.
3. The report gives a mesh-convergence spread and a high percentile, excluding the load and clamp zones.
4. Add `young_mpa` and `poisson` per plastic to `printer.toml`, with sources.
5. Write the ground structure and force density ourselves, citing the papers, without copying the
   2019 script.
6. Add a compression-member buckling check and a mechanism check after filtering.
7. Until the bending coupon results exist, use the as-printed Z factor from section 10
   (`k_z_asprinted`), not the data sheet's Z/XY ratio.
8. Fix in passing: the `cadlib/loads.py` docstring still says the cantilever is checked "one
   layer in from the held end". Since the review fix, sections run along the whole beam.
9. The effort estimate stands at about 4 days. FEA run time, not code, is the new risk: every
   tuned build costs minutes.

## 10. Strength factors beyond infill and walls (owner's research, 2026-11-29)

A wider literature review (process, time and environment, geometry and joints, practice and home
calibration) is kept locally in Russian, outside the repo. Its sources are tagged: peer-reviewed,
manufacturer data sheet, community test, or snippet only. Values marked "unverified" stay so here.

**Main conclusion.** The biggest gap in the check is the inputs, not FEA accuracy:
- how long and how often a load acts: a held or cyclic load cuts the allowable by 3 to 10 times;
- loads across the layers;
- judging by a node peak in a sharp corner.

Isotropic linear FEA with a per-direction criterion and a critical-distance stress at notches is
already about ±20%, which is about the scatter of prints themselves.

### Allowable stress

    allowable = strength_dir(material, direction, goal) * k_z_asprinted * k_T(T_service)
                * k_duration(class) * k_age(environment) * k_seam / SF(criticality)
    stress    = stress at a critical distance (not the node peak), times Kf where the mesh has no fillet

`strength_dir` is the data sheet value until the coupons exist. After calibration it is the
measured strength of coupons printed with the same goal's profile, and `k_z_asprinted` and the
process factors are folded into it.

**Data sheet values are a ceiling.** Bambu test specimens are printed solid, then annealed and
dried. Their Z/XY ratio is 0.68–0.90, while community tests of printed specimens give 0.33–0.67
(CNC Kitchen).

**Material model.** Keep isotropic elasticity and use a max-stress criterion: σ normal to the layers
(from `PRINT_DOWN`) against the Z strength, and in-plane principal stresses against the XY
strength. Interlaminar shear uses Tresca with τ = min(published, 0.5·UTS), from the Ticona design
guide. TPU 95A is hyperelastic: its check stays a warning.

### Priorities, in order of payoff

| # | What | Where | In 7a |
|---|---|---|---|
| 1 | Load class per `LOADS` entry: `short`, `repeated`, `held`, `cyclic` (with a cycle count). `k_duration` = 1.0, 1.0, 0.3 (unverified), and for 10⁶ cycles 0.1 for PLA, 0.2 for others. Basquin for fewer cycles. This replaces the binary `held` creep flag. | `cadlib/loads.py` | yes, first |
| 2 | `k_z_asprinted` per plastic in `printer.toml`: 0.7–0.8 by default, a further 0.5–0.8 for ABS/ASA without a closed chamber, applied to `tensile_z_mpa`. Add a data sheet edition field next to the strengths. | `printer.toml`, `cadlib/config.py` | yes |
| 3 | Concave-edge check in build123d: sharp, or root fillet r < 0.5·h. In FEA, no node peak at a singularity: take the stress at L/2 or exclude a band at an unfilleted edge. Without this, P2 FEA numbers grow as the mesh is refined. | `cadlib/fea.py`, checks | yes |
| 4 | Shell + infill model from the print goal: shell `wall_loops × line_width`, top/bottom layers × layer height, infill E from density (from calibration, the Gibson-Ashby form is unverified for printed gyroid), per-direction criterion. | `cadlib/fea.py`, `cadlib/loads.py` | yes (already planned) |
| 5 | `k_T` and `k_E` tables against `SERVICE_TEMP_C` for PLA and PETG, on top of the HDT check: PLA keeps about 0.38 of its compressive yield at 50 °C, well before HDT. | `cadlib/service.py`, `printer.toml` | yes, small |
| 6 | Process requirements in `PRINT_HINTS` for the `strength` goal: dry filament, `seam_position` away from the tensile fibre, extra walls around inserts, 0.5–0.6 mm inner walls, low fan and closed lid for ABS/ASA, nozzle temperature in the upper third of the window. | bambu-mcp schema first | no, follow-up (with backlog 15) |
| 7 | Joint checks in `cadlib.fasteners`: insert depth (hole 1 mm deeper), boss wall, self-tapping boss OD 2–2.5·d and engagement 2–2.5·d, bearing under heads with a washer hint, snap-fit strain (Bayer formulas, ×0.5 across the layers). | `cadlib.fasteners`, phase 9 | no, phase 9 and a follow-up |
| 8 | Euler and plate buckling for compression members with λ > 25 (PLA λc ≈ 24), a deflection limit (L/200, unverified), `ENVIRONMENT` rules for UV and chemicals. | `cadlib/loads.py`, `cadlib/service.py` | buckling yes (truss struts), rest later |

Not worth it now:
- deposition-history (weld healing) models: CAD lacks the data;
- orthotropic FEA and per-raster orientation: a few percent against the isotropic model with a
  per-direction criterion.

### Calibration: bending coupons instead of a `tensile` coupon

Use three-point bending: two supports, a bucket hung at mid-span, water added until it breaks, then
the bucket weighed. A cantilever in a vice fails at the jaws.
- σ = F·L/(4·Z) and y = F·L³/(48·E·I).
- Example: a 10 × 4 mm bar on a 64 mm span breaks at about 117 N, a 10–12 l bucket.
- The section must be wider than 3–4 perimeters per side, or the coupon is solid and says nothing
  about the infill.

Each condition gets 5 coupons, measured with a caliper and weighed. The factor
k = F_measured / F_predicted is taken as the series minimum or mean − 2·s, never the mean. It is
stored per plastic, orientation and print goal, with the data sheet edition, the colour and the
spool date.

| Series | Coupon | Gives | In 7a |
|---|---|---|---|
| A | bar lying, `strength` goal | XY strength as printed | yes |
| B | same bar standing | Z as printed, replaces `k_z_asprinted` | yes |
| C | solid (100%) lying | splits shell from infill, checks the data sheet | yes |
| D | A and B under 20–30% of the break load, deflection | E_eff for FEA | yes |
| E | weigh every coupon against the slicer estimate | under-extrusion factor | yes |
| F | A and B with `balanced` and `fit` goals | k per goal | later |
| G | PLA/PETG bar held at 25–50% of the break load for days | creep, replaces `k_duration` 0.3 | later |
| H | constant load in a 40/50 °C water bath | `k_T`, `k_E` | later |
| I | M3 insert boss, bucket on the screw | pull-out for PETG/ABS/ASA | later |
| J | snap-fit comb, 1–4% strain | allowable strain per plastic | phase 9 |
| K | a real hook or bracket | checks the whole chain within ±20% | after A–E |

### Consequences for the other repository and for data

- **Versioned `strength` profile.** The factors are true only for the profile the coupons were
  printed with. The `strength` goal in bambu-mcp must become a fixed, versioned profile, and the
  `k` values in `printer.toml` must name that version. Otherwise a profile change silently makes
  the calibration stale.
- **Minimum settings in the manifest.** A part with `LOADS` should carry, in its manifest, the
  minimum walls and infill its check assumed. Then bambu-mcp's variant choice (`speed` allows down
  to 0.6 of the baseline strength) cannot go below them.
- **Data sheet edition.** `printer.toml` has PETG 51/35 MPa (Bambu TDS V3.0). The review read
  48/39 MPa from another edition. Check against the PDF and record the edition.
