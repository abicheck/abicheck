### Fixed

- `build.system` in `.abicheck.yml` now chooses which build system abicheck
  queries. It was accepted and ignored, so a tree with both a CMake and a Make
  build was always queried with CMake. `cmake`, `bazel`, `meson` and `make` run that
  system's query and no other. If that system's files are missing, or abicheck
  has no query for the name (`ninja`), no query runs and the report says
  why. `auto` detects as before.
- When a build query yields no build evidence, `dump` and `compare` print its
  reason on stderr. It was only in the snapshot's coverage rows.
