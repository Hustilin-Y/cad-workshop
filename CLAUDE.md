# CAD workshop: working rules

A project for designing and reworking parts for 3D printing on a Bambu Lab P2S.
Claude Code writes the model as code, builds it, checks it and hands over the files; the user prints them through Bambu Studio.

## Language

- Talk to the user in their language (usually Russian).
- Everything written into the project is in English: code, comments, docs, part READMEs you create, commit messages, CLI output. The user's own existing parts may have Russian comments: leave them as they are.

## Environment

- Windows 11, native. Don't tie code to an OS: paths only through `pathlib`.
- Everything through `uv`: `uv run cad.py ...`, `uv run pytest`. Install nothing globally.
- Network only for `uv add`. Scripts never go online and never talk to the printer (a test checks that).
- No Blender. No automating GUIs (Bambu Studio and the like).
- CAD Workshop itself never connects to the printer or slices. When the owner asks to print, build with `--print-ready` (or `kit`) and hand the manifest `out/<name>.print.json` to bambu-mcp: call its `create_job` tool with the manifest's absolute path when the bambu-mcp service runs on this machine and allows this folder; when it runs elsewhere, run `uv run bambu-mcp upload <absolute path to the manifest> --url <service url>` in the bambu-mcp project (the token comes from the `BAMBU_MCP_TOKEN` environment variable; it prints the job id). Then `propose_job`, `slice_job`, `evaluate_job`, `choose_variant`, `job_status`, `jobs`, and `prepare_print` to print. Claude never starts a print and has no start tool: printing is `prepare_print`, then the owner presses "Стол чистый, печатать" in Telegram (or starts it from Bambu Studio). If the bambu-mcp tools are not available in this session, say so and hand over the 3MF as before (open it in Bambu Studio). A part's slicing wishes go into `PRINT_HINTS` in its model (keys in README, "Printing through bambu-mcp"). Set `goal` in `PRINT_HINTS` from what the part does and say why in `goal_reason`: load gives `strength`, heat or outdoor use gives `strength` plus a suitable `material`, fits (threads, snaps, press fits) give `fit`, liquids or seals give `watertight`, visible decor gives `quality`, test or calibration pieces give `speed` and `cheap` (one key or a list of two). Give the goal OR explicit `walls`/`infill_*` hints: when both are set, the goal's base point wins for the settings it sets (walls, infill and so on). The owner's words override.

## Printer profile

- All tolerances, walls and bed sizes come from `printer.toml` through `cadlib`; no numbers in model code.
- The default nozzle is 0.4; the 0.2/0.6/0.8 profiles are described. If the user says they're fitting another nozzle, change `nozzle_mm` (or pass it to the build) without editing models.
- The default plastic is PLA; PETG, ABS, ASA and TPU (flexible, fits not calibrated) are there too. For heat, outdoors or load, suggest a suitable plastic and say why.
- A part that carries a load declares it: `LOADS = [{"kg": 5, "at": (x, y, z), "dir": "-z", "class": "held"}]` (`"n"` for newtons, `"class"`: `short`, `repeated`, `held` for months, `cyclic` with `"cycles": N`) and `SUPPORT = "-x"` or `("-x", "+x")`. Ask how long and how often it carries, as well as the weight: a held or cyclic load may use only a share of the strength. The build estimates the bending stress along the beam (a beam estimate from the mesh section with the printed shell of the print goal, `cadlib/loads.py`) against the plastic's tensile strength along or across the layers: WARN under `[loads] safety_factor` (3), FAIL under 1, a `Layers` warning with a better `PRINT_DOWN`, a `Creep` warning for PLA under a held load, `Buckling` for a slender strut, `Corners` for sharp inside corners. `build --fea` adds an FEA check (the optional `fea` group, minutes, cached). Ask for the weight, don't guess it.
- A part that lives in heat or sun declares it: `ENVIRONMENT = "car-dash"` (presets in `printer.toml`: room, outdoor-sun, boat-sun, car-cabin, car-dash) or `SERVICE_TEMP_C = 65`. The build fails when the plastic's HDT minus the margin is below it and names the plastics that pass. Put that plastic in `PRINT_HINTS["material"]` and build with `--material` to match.
- What not to print, even when asked: say why and suggest metal or a bought part. Oarlocks and oar pins, engine and motor mounts, lifting and hanging points for people or heavy loads, parts under pressure (gas, steam, hydraulics), moulds for lead or other molten metal.

## Output

- For own parts: STEP + STL + 3MF in `parts/<name>/out/`.
- Preview: a PNG (isometric + 3 projections); always show it to the user.
- Live 3D view: OCP CAD Viewer in the browser, no VS Code needed. The viewer's packages are in the optional `viewer` group: the user runs `uv run --group viewer python -m ocp_viewer` (a local server on localhost:3939), and a model is sent there by a script under `uv run --group viewer` with `from ocp_vscode import show`. It's an optional extra: a build must not fail when the viewer isn't running.

## How to work

- Always start by asking for missing sizes. Don't invent fit sizes: if you don't know a diameter or a distance, ask (a caliper measurement is best).
- Keep a part's parameters at the top of `model.py`, commented in mm. A new part: `uv run cad.py new part <name>`.
- Holes for screws, nuts and heat-set inserts only through `cadlib.fasteners` (ISO sizes + profile tolerances), never drawn by hand. Insert sizes differ between makers: ask for a measurement before using them.
- Disc magnet pockets only through `cadlib.magnets.pocket(magnet("6x2"), p)`: the owner uses neodymium discs up to 10 × 3 and wants nominal sizes taken from sellers, not measured (2026-11-28). The pocket covers the usual ±0.1 mm, its fit comes from `p.magnet_fit_mm` (the `magnet` coupon).
- The workshop logo (the shiba relief) goes on parts with `cadlib.logo.place_logo(body, origin, normal, up, height, mode, p=p)`: with the profile `p`, rims, margin and level heights follow the nozzle and layer. Choose a flat face that is visible in use and, if possible, on top when printing. Size from 15 mm. `mode="deboss"` (flush) for children's things and parts that rub. A part with the logo comes out as a mesh, without STEP; `LOGO = False` in the model brings STEP back. If there's no room for the logo, tell the user rather than squeeze it in.
- Holes for standard shafts (potentiometers, encoders, steppers, small gear motors, square spindles) only through `cadlib.shafts` (`bore`, printed ones `stub`), never drawn by hand. A shaft not in its table: ask for a caliper measurement (diameter, across the flat, teeth) and add it with its source. Its fit comes from the `shaft` coupon.
- Snap-fits only through `cadlib.snaps` (`cantilever`, `catch`, `check_snap` in the model's checks), never drawn by hand. Snaps are opened and closed often unless the owner says once; the arm lies in the bed's plane; print them in PETG (`PRINT_HINTS` material) unless the owner chooses otherwise. The allowable strain comes from the `snap` coupon.
- Clamps, pad bolt patterns and balls for ball-and-socket arms through `cadlib.mounts`, an angle that clicks in steps through `cadlib.joints.rosette`. Measure the board thickness or the pipe Ø with a caliper first. The AMPS pattern has no screw size in any source: ask the owner to measure the pad's screw.
- A part whose shape should follow its loads (brackets, stands, shelf supports, any object) goes through `cadlib.topology`: `tp.optimize(domain, p, LOADS, SUPPORT, keep=[seats, mating faces], avoid=[holes, clearances], print_down=PRINT_DOWN)`. Ask for the weight, how long it acts and where it is held, as for any load; screws are `tp.hole(...)` supports (one screw is a pivot). The domain is a free block or the part's own outline. The volume is sized for strength and for the sag at the loads (`[topology] sag_share` of the lever, or `max_sag=` mm when the owner names a limit). A flat part printed lying takes `planar=True` (B-rep, STEP); otherwise the result is a smooth mesh. The first build runs a preliminary optimisation, `build --topo` the full one (minutes); both are frozen in `topology.npz` beside the model (commit it for examples). Check the result with `build --fea` before calling it strong enough, and say the strengths are unverified until the bend coupon prints. A styled load-driven part goes through `tp.styled(style, ...)` (hitech, gaudi, gaudi-arches, parametric, biomech, plain), not `cantilever_for_load` (deprecated).
- Pots, vases and other vessels only through `cadlib.vessel`: `vessel(outer, p)` from an outer (r, z) profile, then `drain`, `feet` and a loose `saucer`, or a `reservoir` base on a thread or bayonet with vent slots. The wall is a whole, even number of the slicer's perimeters (`p.watertight_lines`, set by the `leak` coupon; `wall_thickness` sizes it to the slicer's line widths in `printer.toml`), the profile stays within 45° of vertical. A vessel that holds water gets `PRINT_HINTS` goal `watertight` (bambu-mcp prints 5 wall loops a face, so walls up to 10 perimeters stay solid). Nothing for food or drink.
- Gridfinity bases and bins only through `cadlib.gridfinity`, never drawn by hand: a drawer base from the drawer's inside size (`drawer_base`, a caliper or tape measure to the mm), bins with `bin_body`. The standard's sizes stay as they are.
- openGrid snaps and Multiconnect slots on a part's back only through `cadlib.opengrid`, never drawn by hand: its sizes are the openGrid standard (CC BY, David D), and a part that uses them carries the attribution line in its README.
- Lettering on parts only through `cadlib.text.label(text, height_mm)`: the font comes from a package, not the system, so it's the same on Windows and Linux. A bare build123d `Text` on Linux without Arial gives an open mesh.
- A fit value nobody has printed yet comes from a coupon: `uv run cad.py coupon <feature>` (hole, press, slide, magnet, thread, leak, bend for the plastic's strength as printed, shaft for a shaft's bore, snap for the snap-fit strain). Magnet pockets come from `cadlib.magnets`. A new kind of fit gets a feature in `cadlib/coupon.py`, not a hand-made test plate.
- For visible parts prefer the `cadlib.style` tools (dialects, lattices, archetypes) and agree the dialect with the owner first: gothic, gaudi, hitech, parametric or biomech. A load-bearing gaudi or hitech bracket can have its bracing laid out for the load: `cantilever_for_load` (cadlib.structure), with the weight asked like any load; it raises root_t towards the safety factor and warns when it falls short. A shelf, whose load may stand anywhere on the arm, takes `load_along="shelf"` (a triangle lattice or an isogrid for hitech, a fan for gaudi). A load hung at the tip keeps the default. parametric and biomech take `cantilever_for_load` too: their lattice is graded by the FEA stress (the `fea` group, minutes, cached). A load that may stand at several places is several `LOADS` entries with a `"case"` name each: the checks take the worst case, not the sum. The cosmetics notes show under "Style" in the report.
- Check printability in the model's `_validate(p)` (walls ≥ `p.min_wall_mm`, room for each hole) with a clear error.
- After every build show the user the PNG preview and the check report before calling the task done.
- Make edits from comments through parameters rather than by rewriting geometry where you can. To try a variant before changing the file: `build <folder> --set NAME=VALUE`.
- After changing `cadlib/`, run `uv run cad.py build --all` as well as the tests: it rebuilds every part, including the user's local ones.
- Keep a short history in the part's `README.md`: what changed and why (for example "clearance 0.2 → 0.3, fitted too tight").
- For a remix: `inspect` the original first, then a plan of edits in 2–4 points, then the edits.
- A new remix: `uv run cad.py new remix <name> <file>`. The original is copied into `source/` read-only, its SHA-256 goes into SOURCE.md, and inspect runs right away. Ask the user for the link, the author and the licence and put them into SOURCE.md.
- STL/3MF are edited with `cadlib.mesh`: `subtract`, `add`, `cut`, `scale`, `rotate`, `mirror`, `repair`. Tools (holes, slots) are built in build123d. A STEP is edited like an own part through `import_step`, which is more precise.
- If the volume change can be worked out in advance, set `EXPECTED_VOLUME_DELTA`, and the build checks it to ±1%.
- Don't touch `remix/*/source/`: the original is read-only; every edit goes into a new file.
- Suggest the print orientation, but the user makes the final choice in Bambu Studio. When the best side isn't obvious (remixes of downloaded models, figurines), run `uv run cad.py orient <folder or file>` and show its PNGs; it ranks sides by islands, base and overhangs. Record the suggested side in the model as `PRINT_DOWN` if it isn't the bottom in the file: the support and overhang checks use it. Explain the "Islands", "Ceilings", "Bodies above the bed" and "Base" warnings to the user rather than ignore them.
- Remind the user to open the STL in Bambu Studio and make sure it shows no damaged-mesh warnings.

## Git

- A public GitHub repository (account Hustilin-Y), a portfolio. `out/` and `remix/*/source/` are always in `.gitignore`: other people's models are never published, except our own generated stubs `remix/example-*/source/` (CC0).
- The user's own parts and work in progress stay local and are not committed; commit only the workshop's code and examples.
- Before committing, check that no one else's models, personal data or paths outside the project got into the index.
- Commit and push only when the user asks.
