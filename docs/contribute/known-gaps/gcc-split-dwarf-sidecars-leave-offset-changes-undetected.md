---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# GCC split DWARF sidecars leave offset changes undetected

The AbiForge split-DWARF fixture reorders two four-byte members while
preserving the record size and the accessors' exported names. The frozen
client reads the opposite sentinel values after the swap. GCC 14.2 emits
GNU skeleton references for DWARF 4 and `DW_UT_skeleton` units for DWARF 5.
Each reference has a matching `.dwo` file and DWO ID. GNU readelf loads both
sidecars from the provider directory. The member DIEs contain the two
changed offsets in the sidecars.

For a pair with inline DWARF, the public binary comparison reports two
`type_field_offset_changed` findings and returns `BREAKING`. With split DWARF
it returns `NO_CHANGE` with both sidecars adjacent to each library. Removing
the replacement sidecars also yields `NO_CHANGE`. The preceding comparison
applies to this live ELF workflow and these GCC layouts.

Reproduce the fixture and its controls with
`python -m abiforge.run.compiler_split_dwarf /tmp/split-dwarf.json --artifacts`.

Index: [Known gaps](../known-gaps.md)
