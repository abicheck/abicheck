### Added

- `abicheck project capture-baselines SDK MATRIX -o OUT` captures every client
  of a `compare-clients` matrix with the same config, client names and
  `profile-map` the comparison uses, checks each client's libraries, header
  depth, required headers and recorded frontend (native GCC records
  `gcc-experimental`), and only then writes one archive keyed by client name
  (or `baseline-member`). A single client without `baseline-member` gets a
  plain BundleFacts archive. New `actions/capture-baselines` wraps it.
- `abicheck project prepare-frontends MATRIX` checks the compilers and native
  GCC plugin the selected profiles need, `--build-gcc-plugin` builds a missing
  plugin and probes that it loads in that exact GCC. A matrix without native
  GCC profiles needs no plugin. A `compile.lang: c` library needs only the C plugin (`gcc_facts.so`) and `gcc`.
- `compare-clients --allow-breaking` (Action input `allow-breaking`) passes a
  matrix whose only blocking cause is an ABI/API break. The gate is decided
  over every declared client from each report's exit contributions, scope and
  library list, and written to `<reports>/gate.json` and the step summary;
  a missing report or library, incomplete scope or crashed worker still fail.
  The Action also gains `prepare-gcc-plugin` and a `gate` output.

### Changed

- `compare-clients` now fails before analysis when a selected compiler or GCC
  plugin is unavailable, and fails a client whose report omits a library from
  `release.libraries`. A `capture-baselines` archive needs no
  `baseline-member`: each client reads the profile named after it.
