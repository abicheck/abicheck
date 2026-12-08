---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# Reduced GCC debug level reports signature breaks on an unchanged library

The AbiForge debug-level fixture exports a single C-linkage accessor of
a C++ packet. GCC 14.2 compiles the same original source at levels two
and one in DWARF 5. Both providers export the same accessor and the frozen
client returns the same sentinel value. The level-one ELF retains line
information and omits the record members available in the level-two ELF.

With the level-two library as baseline and the level-one original library
as replacement, the public binary comparison returns `BREAKING` and
reports `type_removed`, `func_return_changed`, and `func_params_changed`.
A separate control swaps the fields under level two. Both offset findings
in that comparison correspond to the offset swap seen by the frozen client.

Reproduce the public comparisons with
`python -m abiforge.run.compiler_debug_levels /tmp/debug-levels.json --artifacts`.
The normalized CLI results are in the receipt's `controls.public_comparisons`.

Index: [Known gaps](../known-gaps.md)
