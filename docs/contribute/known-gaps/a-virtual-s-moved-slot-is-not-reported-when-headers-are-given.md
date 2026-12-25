---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# A virtual function's moved slot is not reported when headers are given

Index: [Known gaps](../known-gaps.md).

**Status (2026-12-25): OPEN.** The generated-edits campaign found it (seed 20261225, index 21).

```cpp
struct C2 { virtual int f(long long); bool m; };  // the new version drops m
struct C3 : virtual C2 { virtual int g(long); };
```

Without `m`, `C2` is nearly empty and becomes the primary base of `C3` (Itanium
C++ ABI 2.4). `C3::g` moves from slot 0 to slot 1. From debug information alone,
`compare` reports `type_vtable_changed` with "vtable slot index changed for
C3::g: 0 → 1". With headers it reports the size changes, `vtable_slot_count_changed`
and `vtt_entry_target_changed`, but no finding names `C3::g`. The verdict is
`BREAKING` in both cases.

The slot is in `Function.vtable_index`. The DWARF snapshot fills it; CastXML and
Clang state no slot, and the header snapshot takes only record layouts from the
debug information (`extract/dwarf_layout_backfill.py`).

**The fix.** Read each virtual's slot from DWARF when headers are given and store
it on the header's function. This adds per-method findings wherever a header
comparison reports a changed vtable, so the catalog's expected kinds, the
corpus baselines and the extractor generation change with it.

The verifier's rule (`abiforge/model/claim_rules.py`, `record.vtable`) does not
accept `vtable_slot_count_changed` as an answer: that finding names no method.
A campaign whose seed draws this shape therefore fails until the gap is closed.
