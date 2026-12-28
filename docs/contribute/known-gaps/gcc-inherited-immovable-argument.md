---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# Clang header and source evidence misses GCC 14's inherited immovable stack argument

Index: [Known gaps](../known-gaps.md).

**Status: OPEN.** The SysV AMD64 fixture defines a derived record that
inherits a base constructor taking an integer. Changing the base's only
nontrivial move constructor to a deleted one leaves both copy and move
unavailable. C++17 prvalue call sites remain valid.

GCC 14 uses an invisible reference for the nontrivial move-only derived
argument and a stack slot for the immovable derived argument. Clang 19
uses an invisible reference for both. The base argument and both return
paths keep their indirect conventions on this transition. The released
GCC client sees a different inherited argument in both directions.

The Clang L2 and L4/L5 comparisons report the deletion as
`API_BREAK` and the reverse transition as `COMPATIBLE_WITH_RISK`. Neither
has a call-transport finding for the derived argument. A separate
comparison swaps a GCC provider for a Clang provider built from the same
immovable header and finds only compatible metadata changes. The frozen
GCC client sees the new argument transport here too.

The case is bounded to the fixture and toolchains exercised by
`tests/test_sysv_cxx_deleted_moves.py::test_cxx_frozen_deleted_moves_at_l2`.
A matching compiler's binary lowering or frozen client evidence is needed
to establish the inherited transport.
