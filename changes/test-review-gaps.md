### Added

- A test that each example's committed `topology.npz` holds the key of every build of it that reads the file (`example-topology` and `example-topology-plate` default and `--material petg`, `example-styles` in its four `DRIVEN` dialects), so a stale frozen result fails the fast suite with the command that refreezes it.

### Changed

- CI builds every model with `CAD_TOPOLOGY=frozen`: a stale or missing frozen topology result fails the build instead of being recomputed silently. Local builds still recompute.

### Fixed

- Stale frozen topology results refrozen: the `--material petg` results of both topology examples (full runs) and the `DRIVEN` results of `example-styles` (preliminary, as before) no longer matched their inputs.

### Fixed
- The frozen topology key no longer hashes how a solid is triangulated: Windows and Linux mesh a
  hole to the same vertices but other triangles, so a `topology.npz` frozen on the PC never matched
  on the server or in CI. A CAD solid is keyed by its B-rep (volume, area, centre of mass, face and
  edge counts), never by a mesh, since curved solids tessellate to different vertex counts on the two
  systems. A mesh is keyed by its sorted, rounded vertices. Results frozen under the old key are
  still read and move to the new one on the next build.
