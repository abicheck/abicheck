### Fixed

- **`aggregate --discovered-only` no longer passes on an empty set** — a
  directory with no usable report exited 0 with "coverage: complete", so a
  failed artifact download read as a clean gate. It now exits 1 with coverage
  `empty`. A run with at least one analyzed report is unchanged, and so is
  `--manifest`.
