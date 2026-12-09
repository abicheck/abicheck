### Changed

- `abicheck.compare.surface_coverage` records an unexplained surface
  difference whose type the detectors exclude as out of scope, with a
  reason (`SCOPE_REASONS`), counted apart from explained and residual
  (ADR-096). `abicheck.compare.surface_delta` labels stored entity-id scopes
  as C++ spells them (`type:ns::S`) instead of each segment's `repr`.
  Internal only: no report field, exit code or default changes.
