### Added
- A test that no committed `topology.npz` of an example holds a result that none of its `FROZEN_BUILDS` reads: a refreeze keeps the old key beside the new one, so stale results used to pile up unnoticed.
