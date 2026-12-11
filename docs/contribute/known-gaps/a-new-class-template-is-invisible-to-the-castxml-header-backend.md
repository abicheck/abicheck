---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# A new class template is invisible to the castxml header backend

Index: [Known gaps](../known-gaps.md)

**Status (2026-12-10): OPEN.** A header that gains an uninstantiated class template (`template <class T> struct TpNew { T v; };`) reports `type_added` (COMPATIBLE) on the clang header backend. On the castxml backend the same pair reads `NO_CHANGE` with no finding. Nothing breaks, but the API grew and the report does not say so.

## Why

castxml writes a class template only as its instantiations. A template that no header translation unit instantiates, and that no `extern template` names, leaves no record in the castxml dump, so the new snapshot has nothing to compare. The clang backend reads the primary template from the AST and records it.

## Reproduction

abiforge operator `template_added` on seed `cxx_more` (`abiforge/operators/aliases.py`). With `expected={"TYPE_ADDED"}` and a COMPATIBLE bound, the `hb_clang` cell passes and every castxml cell (gcc and clang producers) reads verdict `NO_CHANGE`, issues `missing:TYPE_ADDED`, `weaker-than:COMPATIBLE`. The operator keeps its `NO_CHANGE..COMPATIBLE` bound until castxml reports the addition (a strict-xfail entry in `abiforge/known.py` is growth the no-growth ratchet refuses without maintainer sign-off). The canary `tests/test_known_gap_canaries_extraction.py::test_castxml_new_class_template_reads_no_change` pins the current castxml answer.

## Fix direction

Record a declared class template from the castxml path too, for example from the header graph's declaration nodes (`decl://<qualified name>`), so a new primary template becomes `type_added` on both backends. When that lands, tighten `template_added` to require `TYPE_ADDED`.
