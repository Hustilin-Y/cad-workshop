### Added
- `order list` names a part whose print manifest was built for another plastic than the order's `material`.

### Changed
- A failed build, kit, list of names, coupon or probe renames its 3MF, STL and STEP to `<name>.failed.*`, so they are not printed or sent by mistake. The next good build removes them.
- `cad.py kit` and `cad.py names`: parts whose `PRINT_HINTS` ask for a brim are laid out by the plate rule (at least 14 mm apart) also when they fit one plate in rows, where their brims used to touch.
- A new approval sheet, or `order quote --force` with another price, withdraws the customer's earlier yes: status `approval` until `order approve`.
- The Telegram add-in's rules no longer call the full test suite a 30 s run: on the server only the tests of what changed.

### Fixed
- `order approve` and `order list` notice a change in a shared module (`parts/lamp-hanger/hanger.py`), a refrozen `topology.npz` and the part's other files; `order approve` also a changed clearance in `printer.toml`. Approvals recorded earlier stay valid.
- A part in colours is checked for heat (`ENVIRONMENT`, `SERVICE_TEMP_C`) in every filament's plastic, not only the build's.
- A downloaded 3MF's modifiers, negative parts, support blockers and objects switched off for printing came back as solid material: they are left out and named by `inspect`, `check` and the build. Several parts kept in one file of a Bambu Studio project were each read with all the others' meshes.
- `cadlib.mesh.repair` (and `load_source`) opened a closed download whose flat faces are closed by zero-area triangles at T-junctions: it dropped them, could not fill the gap and the build failed with "the mesh is not closed". Such a triangle is now flipped into its neighbour (the same surface, no zero-area triangle left), and one that cannot be flipped stays, with a note, when dropping it would open a closed mesh.
- `cad.py probe` on a part with `COPIES`: it found no zones.
- An old print manifest no longer survives a model that stopped loading or a wrong `--set`; a syntax error in a model is a message, not a traceback.
- A damaged STL, 3MF, STEP or OBJ is a message, not a traceback, and `new remix` leaves no folder behind. A 3MF that unpacks to over 500 MB is refused before it is read.
- `cantilever_for_load` (deprecated) used the default `printer.toml` for gaudi and hitech whatever `printer` said.
