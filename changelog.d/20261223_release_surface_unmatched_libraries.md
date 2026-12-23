### Fixed

- **`public_surface_reconciliation` counts every library a release ships** —
  a library that was not compared (no counterpart, or out of scope) left its
  exports out of its own side, so OLD "lacked" symbols it exports and the block
  still said `coverage_complete: true`. Its export table is now read. A library
  the new release was not given, and that nothing proves removed, makes the
  symbols it exported unresolved in NEW instead of missing; a declaration no
  library exports is reported as before. A symbol provided by a library that is
  new in the release no longer reads as a missing export. Stored `BundleFacts`
  comparisons follow the same rule.
