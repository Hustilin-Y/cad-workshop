### Added

- A test that each example's committed `topology.npz` holds the key of every build of it that reads the file (`example-topology` and `example-topology-plate` default and `--material petg`, `example-styles` in its four `DRIVEN` dialects), so a stale frozen result fails the fast suite with the command that refreezes it.

### Changed

- CI builds every model with `CAD_TOPOLOGY=frozen`: a stale or missing frozen topology result fails the build instead of being recomputed silently. Local builds still recompute.

### Fixed

- Stale frozen topology results refrozen: the `--material petg` results of both topology examples (full runs) and the `DRIVEN` results of `example-styles` (preliminary, as before) no longer matched their inputs.
