### Changed

- Baseline snapshots and bundle-facts files are now written at zstd level 11
  instead of 19. On real snapshots the files are 6–19% larger, and
  compression is 10–55× faster (libclang-cpp: 37.7 s → 0.67 s). The decoded
  document is unchanged. Set `ABICHECK_SNAPSHOT_ZSTD_LEVEL=19` for the old
  trade-off (ADR-059, 2026-12-05 amendment).
