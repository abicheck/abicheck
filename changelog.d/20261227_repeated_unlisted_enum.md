### Fixed

- A stored snapshot with two enums of one name that debug information only
  declares keeps their enumerators unknown. They read as listed after a reload,
  so a comparison could report enumerators as removed.
