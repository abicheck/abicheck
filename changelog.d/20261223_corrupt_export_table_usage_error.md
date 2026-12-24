### Fixed

- **A library whose export table is corrupt exits `64` however it is
  damaged** — a truncated one exited `64` while one with an overwritten or
  missing dynamic symbol table exited `1`. An unreadable library that `deps`
  finds while walking a root is still `1`: the binary you named was usable.
