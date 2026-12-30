### Changed

- abicheck no longer keeps snapshots and header parses in `~/.cache/abi_check`
  between runs (ADR-100). A one-off comparison is faster and leaves nothing on disk.
  Set `ABICHECK_PERSISTENT_CACHE=1` to keep them, for example to repeat a comparison
  locally or on a self-hosted runner. Findings do not change. The old directory is
  no longer used and can be deleted.

### Fixed

- Without a persistent cache, libraries of a release that share headers no longer
  parse them once each.
