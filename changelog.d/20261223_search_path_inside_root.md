### Fixed

- **`--search-path` accepts a directory that exists only inside the root** —
  `deps tree --root IMAGE --search-path /opt/lib` looks in `IMAGE/opt/lib`, but
  exited `64` unless `/opt/lib` also existed on the machine running abicheck.
  `deps compare`, and `compare`/`dump --follow-deps` with `compile.sysroot`,
  follow the same rule. A directory that exists in neither place is still
  refused, and one found only on the host is now named in a warning, because
  nothing in it was searched.
