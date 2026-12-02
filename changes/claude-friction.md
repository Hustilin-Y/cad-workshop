### Changed
- Plastic-on-plastic friction is per plastic: `snaps.friction(material)` reads `friction_mu` from the plastic's `[materials.*]` table, falling back to 0.3 (`snaps.FRICTION`). Snap forces and the ratchet's default undercut (`ratchet.layout`, stored as `Layout.mu` and used by `check_ratchet`) take it.
