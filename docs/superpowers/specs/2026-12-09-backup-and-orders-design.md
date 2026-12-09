# Backup (C6), order record (C1), brief and measurement sheet (C2)

Date: 2026-12-09. Order readiness block C of `plans/2026-11-28-feature-roadmap.md`.

## Why

The owner is about to take paid made-to-measure orders. Today the owner's models live only on the
PC's disk E: (about 50 local part and calibration folders, never committed), and `bambu.db` (jobs,
prints, spools, calibrations) only on the server, with hand-made `.bak` copies on the same disk. A
power cut has already zeroed a git ref once. An order also has no record of who it is for and what
was promised, and wrong sizes from the customer are the main risk of an order.

## Owner's decisions (2026-12-08)

- Copies in three places: the PC, the server and Google Drive. Everything goes to Drive, customer
  data included.
- The models also go to a private GitHub repository, for the history of each model.
- Nothing is deleted automatically: every copy is kept until the owner decides to delete it.
- The server takes the database snapshots and uploads to Drive (it is always on). The PC sends the
  models and orders to the server once a day and keeps a copy of what is on the server.

## Goals, non-goals, anti-goals

- Goals: a daily copy of models, orders and the print database in three places, a history of every
  model, a restore procedure that was tried once, a record per order, a brief and a measurement sheet.
- Non-goals: building a part from the measurements (`measure.toml`, phase 24 stays as it is),
  customer prices (C5), approval images (C3).
- Anti-goals: other people's models in any GitHub repository (they go only to the private Drive
  copy), the logo or customer data in the public repository, a backup that silently stops (each run
  leaves a state file and `status` says how old the last good copy is), cad-workshop code that goes
  online (its rule stays: the backup is a separate project).

## Approaches considered

1. **One script on the PC** doing everything. Simple, nothing new on the server, but no database
   snapshot while the PC is off.
2. **Split, chosen by the owner:** the server snapshots the database and uploads to Drive on its own
   timer; the PC pushes models and orders to the server, pushes the model mirror to GitHub and pulls
   the server's copies.
3. restic or borg: rejected, neither is installed, and a new tool is not worth it for a few MB.

## Design

### Where the code lives

A separate private repository `workshop-backup` (`E:\Projects\workshop-backup`): cad-workshop keeps
its rule that its scripts never go online (`tests/test_no_network.py`). It holds:

- `backup_pc.py`: the PC side (stdlib, `ssh`, `git`, `tar` streams through Python's `tarfile`).
- `backup_server.py`: the server side (stdlib only, the server's `python3`).
- `deploy/`: a systemd user timer for `shiba-srv` (the user has linger) and a Docker Compose file for
  the rclone uploader, the same pattern as Lecture Bot's backup (image `rclone/rclone:1.75.2`, which
  is already on the server).
- `install-task.ps1`: the PC's scheduled task.

### Server (`/srv/backups/`, owned by `shiba-srv`)

- `bambu/bambu-<date>T<time>.db`: a consistent snapshot through SQLite's backup API (WAL included),
  checked with `PRAGMA integrity_check`, skipped when identical to the previous one.
- `pc/current/`: the PC's files as last sent. `pc/snapshots/<date>/`: a hard-linked copy of
  `current` per day the PC sent something (unchanged files take no space).
- `state/*.json`: when each step last ran and how it ended.
- The daily timer (03:00) takes the snapshots. The rclone container uploads at 04:00 with
  `rclone copy` (never deletes) to `gdrive:CadWorkshop/`: `bambu/`, `pc/snapshots/`, and
  `/srv/bambu/data/{jobs,models}` (read-only mounts).

### PC (daily task, and at logon when a day was missed)

1. **Model mirror to GitHub:** copy the model set into `E:\Backups\cad-workshop-models` (a git repo
   with the private remote `Hustilin-Y/cad-workshop-models`), commit when something changed, push.
   The set: `parts/`, `calibration/`, `assets/`, and each `remix/<name>/` that has `remix.py`,
   `SOURCE.md` or `README.md`, without `out/` and without `source/` (other people's files never go to
   GitHub, as cad-workshop's `.gitignore` says).
2. **Send to the server:** the whole cad-workshop working tree except `.git`, `.venv`, `out/`, caches
   and `.claude/worktrees`, so `orders/` and other people's sources included. Only changed files go
   (a manifest of size and mtime against the server's), deletions are sent as a list, and the server
   then takes the day's snapshot.
3. **Pull from the server:** the database snapshots and `/srv/bambu/data/{jobs,models}` into
   `E:\Backups\workshop\`, only files the PC does not have yet.

`backup_pc.py status` prints the age of the newest copy in each place and fails when one is older
than two days. `--dry-run` lists what would move.

### Restore

`README.md` of `workshop-backup` gives the steps: a model folder from GitHub or a snapshot, the
database from the newest snapshot (stop bambu-service first, the owner's OK), a whole PC from Drive.
The database restore is tried once on a copy during acceptance.

### Orders (C1, in cad-workshop)

- `orders/` is gitignored. `uv run cad.py order new <slug>` creates `orders/<yyyy-mm-dd>-<slug>/`
  with `brief.md`, `photos/` and `files/`. `uv run cad.py order list` prints a table: id, status,
  customer, deadline, parts.
- `brief.md` starts with a TOML block between `+++` lines (status, customer, contact, deadline,
  quote, approved date, parts, bambu-mcp job and print ids) read by `order list`, then sections:
  need, measurements, revisions, approval, notes.
- Status values: `brief`, `measuring`, `modelling`, `approval`, `printing`, `delivered`, `cancelled`.

### Brief and measurement sheet (C2, in cad-workshop)

- `templates/order/questions.md`: questions for the owner to ask, common ones (what it mates with,
  load and how long, outdoors or heat, count, colour, deadline, photos) and a section per part type
  (fits onto an object, mount or bracket, replacement of a broken part, box or enclosure, organiser
  or Gridfinity, sign or name plate, pot or vase).
- `templates/order/measure-sheet.md`: a sheet for the customer: which sizes, with which tool
  (caliper, tape, ruler), how to photograph with a ruler, sane ranges that catch a wrong unit.
- `order new` copies both into the order folder, so each order keeps the version it was sent.

## Left to the builder

File names inside the scripts, the exact manifest format, the timer minutes, test layout.

## Calls made without the owner (can be changed)

- The backup is a separate private repository, because of cad-workshop's no-network rule.
- The private model repository is named `cad-workshop-models`.
- Drive folder `gdrive:CadWorkshop/`.
- Templates are in English like the rest of the project; a customer copy in Ukrainian or Russian is
  the owner's call.
