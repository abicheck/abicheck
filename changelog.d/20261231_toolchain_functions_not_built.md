### Changed

- A CastXML header scan no longer builds the toolchain-header functions that
  dependency scoping then drops. One Intel SVS `dump` with headers takes about
  20% less time (398 s to 318 s). `dump --include-system-declarations` still
  records them all.

### Fixed

- `public_reachability_changed` no longer reports standard-library and other
  toolchain functions as entering or leaving the library's public headers.
