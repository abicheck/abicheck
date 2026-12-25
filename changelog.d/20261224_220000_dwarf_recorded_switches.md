### Fixed

- A rebuild that moves a by-value `__m256` or `__m512` between a register and memory (`-mavx`, `-mavx512f`, `-march=`) is now reported as `value_abi_trait_changed` on x86-64, x32, i386 and, for Clang, Windows. The place is read from the switches each unit records. When they are not recorded, the JSON report lists the function as declined.
- The compiler switches Clang records for Apple targets (`DW_AT_APPLE_flags`) are now read.
- Clang units built with `-g1` or `-gline-tables-only` and recorded switches are now disclosed as reduced debug info. They were read as complete.
- When the DWARF line table does not name a declaration's file, the snapshot now records the limitation. A directory index past the table is no longer taken for the compilation directory.
- Clang 14 to 17 units in DWARF 4 that record their switches now state default alignments, so an added or removed `_Alignas` is reported.
- A comparison without headers no longer stops with `SemanticIrAuthorityError` when one side leaves a typedef undefined and a record name has several definitions.
- When a record name has several definitions, its alignment now comes from the definition compared. A record could be reported as packed, or not, depending on the link order.
