### Fixed

- **A relocated icpx no longer makes two snapshots `not_comparable`** — the
  carve-out that ignores clang's `InstalledDir:` line for a byte-identical
  compiler (same `compiler_sha256`) also accepts the
  `Configuration file: <InstalledDir>/../icpx.cfg` line icpx prints after it,
  compared by its install-relative path. A config file outside the install
  tree, or a different one, still mismatches.
