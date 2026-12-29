---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# Local RTTI can leave an old client's failed cross-cast graded as a source break

Index: [Known gaps](../known-gaps.md).

**Status: OPEN.** A polymorphic class in a public header narrows a nonvirtual
direct base from public to private. A frozen client's cross-cast through a
different public base previously succeeded and now returns null. The stripped
library keeps the concrete class's RTTI local and retains its exports. L2
reports `base_class_access_narrowed` with `API_BREAK`.
The same verdict occurs when narrowing the direct base of a thrown type
causes an already-linked base-class handler to fall through to `catch (...)`.

The binary detector in `diff_elf_layout.py` can read direct-base access when
the concrete class exports its Itanium RTTI descriptor. The paired exported
witness reports `rtti_inheritance_changed` and gives a breaking verdict
without headers. Source access alone also covers non-polymorphic classes and
other cases where old binaries have no such cross-cast. A stronger verdict
needs evidence tying the narrowing to runtime RTTI.

The gate discrepancy is pinned by
`tests/test_sysv_cxx_casts.py::test_l2_and_frozen_client_on_cross_casts`.
