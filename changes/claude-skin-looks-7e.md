### Added
- Contact zones for loads: `"contact": {"kind": "pad", "length": L}` (the default kind, a board resting on the part), `{"kind": "face", "size": s}` or `{"kind": "eye", "d": pin Ø}` in a `LOADS` entry. `tp.optimize` and `tp.styled` keep the zone solid and spread the force over it, as `build --fea` does. Without one a load stays at its point.
- `tp.styled("hitech-warren", ...)`: hitech with an even Warren web between its members, an option.
- `lattice(..., even=True)`: hex and tri grids shifted to keep the most whole cells, organic seeds of one spacing relaxed by Lloyd steps.

### Changed
- The flat skins draw a few load-sized members (roadmap 7e). The optimised outline is reduced to key points, and the least-volume truss keeps two or three bars, at least the style's floor wide (4.5% of the domain's diagonal) and in 0.5 mm steps:
  - `plain`: smooth members;
  - `hitech`: straight bars;
  - `gaudi`: an arch and a tie.
- `parametric` and `biomech` fill the panel between those members with an even lattice of one cell size and print-minimum bars, like the old cantilever gusset.
