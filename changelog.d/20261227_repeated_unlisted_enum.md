### Fixed

- A stored snapshot with two enums of one name that debug information only
  declares keeps their enumerators unknown. They read as listed after a reload,
  so a comparison could report enumerators as removed.
- An enum that C code names with `typedef enum {...} E;` or
  `typedef enum E E;` and that changed its size is reported once at binary
  depth. Every function and field that uses it was reported as retyped too.
