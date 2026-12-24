### Fixed

- **A symbol moved to a sibling library is reported with headers too** —
  `bundle_provider_changed` disappeared from a release `compare` as soon as
  `-H` was given, because a header that still declares the symbol turns the
  per-library removal into `func_visibility_changed`. The finding is now read
  from the libraries' export tables, for functions and variables at every
  evidence level, and also names a move into a library that is new in the
  release.
