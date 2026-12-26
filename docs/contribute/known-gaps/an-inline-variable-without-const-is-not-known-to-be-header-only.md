---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# An inline variable without `const` is not known to be header-only

Index: [Known gaps](../known-gaps.md).

**Status (2026-12-25): OPEN.** `inline int counter = 1;` that the library never
uses has no export, so each client owns its object and a retype to `long` can
break a rebuild only. The comparison reports `var_type_changed` and
`var_alignment_changed` as `BREAKING`. `Variable` records neither `inline` nor
the initializer of a mutable object, so the declaration cannot be told from
`extern int counter;`, whose definition the library owes and whose retype is a
real break. `model/header_only_definition.py` therefore accepts only constants
with an initializer and objects with internal linkage.

**The fix.** Record `inline` on `Variable` in both header backends (a new
snapshot field) and accept it in `is_header_only_variable`.
