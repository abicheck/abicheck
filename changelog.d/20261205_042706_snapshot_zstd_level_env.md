### Added

- **`ABICHECK_SNAPSHOT_ZSTD_LEVEL`** — sets the zstd level (1–22, default 19)
  for `.json.zst` snapshots, `--bundle-facts-out` documents and `.zip`
  bundle-facts archive blobs. Lower it for a snapshot made and read in the
  same CI run: on a oneDAL SDK release, level 3 cut compression from 110 s
  to 0.5 s for a 16.9 MB file instead of 10.7 MB. The decoded content is
  the same at any level.
