---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# An enum that new debug info only declares reads as having lost its enumerators

Index: [Known gaps](../known-gaps.md)

**Status (2026-12-25): OPEN.**

Old library: some unit defines `enum class E : int { A, B, C };`. New library: every unit holds only `enum class E : int;`. DWARF then has a `DW_TAG_enumeration_type` with `DW_AT_declaration` and a size, and no enumerators.

The snapshot keeps `E` with its underlying type and an empty member list, the same value an enum defined as `{}` has. `_diff_enums` therefore reports `E::A`, `E::B` and `E::C` as removed, which is BREAKING. The debug info gives no evidence for that.

To close the gap, `EnumType` has to state that its members were not observed. That is a new stored field: it needs a schema version, a default for older snapshots, and `_diff_enums` has to skip the members and disclose that it did. Skipping an empty member list without that field is no fix, because it would hide a real removal of every enumerator.
