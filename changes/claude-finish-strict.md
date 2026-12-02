### Added
- `finish.soften` and `finish.bevel` take `strict=True` for edges that do a job (a lead-in chamfer on a fit): an edge that would be halved or skipped stops the build instead. The report note for skipped edges now says where they are (up to three midpoints). Return values unchanged. From the book proposals (Ousterhout).
