### Added

- `typedef_added` (compatible): a typedef or alias that only the new side
  declares is now reported. Before, `compare` emitted a finding when a
  typedef was removed or retargeted but said nothing when one was added,
  so a new public alias never reached the report. Standard-library and
  other non-ABI-surface names are excluded the same way as for removals,
  and the successor of a version-sentinel rotation
  (`png_libpng_version_1_6_47`) stays covered by `typedef_version_sentinel`.
  Found by ADR-096's surface-residual measurement.
