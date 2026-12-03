### Changed

- **Snapshot codec is the single entry point for storage callers** — code outside `abicheck/storage/snapshot_*` now imports snapshot encode, digest, evidence, lazy-decode and normalization helpers from `abicheck.storage.snapshot_codec` instead of the individual `snapshot_*` slice modules. No behaviour or on-disk format change; a boundary test fails any new direct slice import outside an explicit allowlist.
