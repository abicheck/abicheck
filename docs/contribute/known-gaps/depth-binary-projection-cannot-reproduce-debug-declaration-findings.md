---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# `--depth binary` on a header-built snapshot misses debug-only declaration findings (2026-10-25)

Index: [Known gaps](../known-gaps.md)

**Status (2026-12-09): PARTIAL, narrowed.** Residual of bug class `evidence.depth_projection_diverges_from_shallow_dump`.

Fresh ELF snapshots with headers retain return and parameter types for exported functions with DWARF subprogram records. A binary-depth comparison uses this evidence where both sides have it. The projected type comparison remains independent of the header so it can detect a C23 `_BitInt` width change in DWARF when the header backend cannot read it. `tests/test_dwarf_callable_signatures.py` verifies saved, mixed-source and legacy comparisons. `tests/test_depth_projection_matches_shallow_dump.py` compares the projection with independent binary-only dumps across the catalog.

The report lists evidence that remains unavailable at binary depth and grades the comparison `partial`. A fresh snapshot can still lack the matching subprogram record for a particular export. Legacy snapshots can lack the exported-callable inventory entirely. The legacy canary verifies that absent evidence does not become a fabricated signature change.

- **Debug-info object types and alignment.** Fresh ELF snapshots preserve types and alignment for exported objects with matching DWARF records. The ABIForge object replay checks the comparison against an independent compiler witness and a binary-only dump. Typedefs, template arguments and some function-specific attributes still depend on a binary-only dump.
- **Record relations.** The persisted debug layout (`DwarfMetadata.structs`)
  carries size, alignment and field offsets. It does not carry bases,
  vtable slots, member access or field cv-qualifiers. So `type_vtable_changed`,
  `type_base_changed`, `vptr_introduced`, `base_class_offset_changed` and
  `field_became_const` are missed. A base class's tail growth reads as
  `type_field_added_compatible` rather than as its derived classes' layout
  change.
- **Type scope.** The projection keeps the debug layouts of types the
  header surface made public and that are present on both sides. A
  binary-only dump scopes by debug-info reachability from the exported
  subprograms and reports a layout present on one side as `type_removed` or
  `type_added`. The projection does not, because debug info lists the types
  the compiled code uses, not the types a library declares.

The remaining work is to retain the type relations and typedefs, expand the exported-callable attributes supported by the projection, and extend the reachability rules to the debug graph. `tests/test_depth_projection_declaration_gap.py` checks the verdict and the scope of the assurance report.
