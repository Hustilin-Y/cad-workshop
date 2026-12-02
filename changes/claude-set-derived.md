### Fixed
- `--set NAME=VALUE` recomputes the parameters a model computes from `NAME` at import (`OUTER_FILLET = INNER_FILLET + THICKNESS`), in source order and through chains, and prints each as `recomputed ...`; before, they kept their old value and the variant was built with stale sizes. A name also given with `--set` keeps the given value. From the book proposals (Ousterhout).
