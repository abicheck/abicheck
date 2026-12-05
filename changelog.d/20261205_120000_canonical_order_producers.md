### Changed

- Snapshot writes no longer rebuild every entity-id and semantic-IR dict
  during canonicalization: those producers now emit keys in canonical order,
  so the write path reuses them. Stored bytes are unchanged.
