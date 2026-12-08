---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# A client-owned key function can hide a polymorphic layout change

The AbiForge fixture defines a polymorphic class's virtual destructor
and vtable in the frozen executable. Its two GCC-built providers
export the same accessor and use the class through a pointer. The
replacement swaps two integer fields. The frozen client observes the
different member positions while continuing to load the same export.

Default debug emission puts a declaration DIE in each provider.
The public binary comparison returns `NO_CHANGE` for the swap.
Building both providers with `-femit-class-debug-always` emits their
complete member layouts without moving the vtable. The comparison then
returns `BREAKING` and reports both changed offsets. Comparing unchanged
layouts with full class debug information on the baseline and a
declaration on the replacement returns `COMPATIBLE_WITH_RISK`.

Reproduce the public comparisons with
`python -m abiforge.run.compiler_debug_retention /tmp/debug-retention.json --artifacts`.
The receipt pairs the public verdicts with the client result and the
observed DIEs and ELF symbols.

Index: [Known gaps](../known-gaps.md)
