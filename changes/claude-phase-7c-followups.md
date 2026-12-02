### Added
- Topology: a sag limit (`max_sag`, or `[topology] sag_share` of the load's lever, L/100 by default) sizes the volume with strength.
- FEA: screw bores held as radial and axial springs (a pivot each), a lone bore refused.
- `tp.styled(style, domain, p, LOADS, SUPPORT, ...)` (roadmap 7d): the optimised layout drawn in a dialect: `hitech` (a least-volume truss in the outline), `gaudi` and `gaudi-arches` (arches and ties, or arches alone), `parametric` and `biomech` (stress-graded lattices, cells chained along slender members), a graded gyroid for 3D `parametric`, `plain`.
- Planar topology in any plane (`plane="yz"` or `"xz"`).
- `optimize` and the skins log their stages on stderr while a result is computed.
- `parts/example-styles` builds `--set DRIVEN=True` through `tp.styled`.

### Changed
- `cantilever_for_load` is deprecated (a style note says so) in favour of `tp.styled`; it stays one more phase.
- The volume corrections of `--topo` never step below a volume already found unsafe; a body whose loaded part has come loose counts as unsafe.
- CI runs the tests marked `slow` in their own job (`pytest-slow`) beside the main one, so the suite fits the time limit; the heaviest topology and skin tests are marked `slow`.

### Fixed
- FEA hung for hours on a body with pieces not connected to the support (a singular stiffness): it now fails at once naming the pieces, and CG is capped with a residual check.
- `--topo` over-built a part (×12 against ×3) when the fine grid read a volume safer than the coarse one.
- `strip_lattice` crashed on a member with no room for a seed.
