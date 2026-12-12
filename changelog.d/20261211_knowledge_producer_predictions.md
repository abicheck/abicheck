### Added

- `compare` predictions now also fire on compiler switches the binaries' DWARF producer strings record (gcc writes them with `-g`), so a plain binary-plus-DWARF comparison with no build data reports, for example, that an added `-fshort-enums` should change enum and record sizes, and whether it did. The `build_changes` entry names `DW_AT_producer`.
- A second probable cause: several declared functions or variables losing their export in one release are attributed to the new build compiling them hidden (`-fvisibility=hidden` without an export macro), with the remedy (ADR-098).

### Fixed

- A knowledge prediction is now confirmed by a finding the catalog relates to the predicted kind: a `STRUCT_SIZE_CHANGED` from header evidence confirms a predicted `TYPE_SIZE_CHANGED` instead of reading `not_observed`.
