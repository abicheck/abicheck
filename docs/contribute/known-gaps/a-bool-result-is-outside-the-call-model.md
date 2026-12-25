---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# A `bool` result is outside the call model

Index: [Known gaps](../known-gaps.md).

**Status (2026-12-25): OPEN.** `void f(int)` that becomes `int f(int)` keeps
every old call valid, and a header comparison proves it (ADR-094 D8): the
verdict is `API_BREAK`. The same edit to `bool f(int)` reads `BREAKING`.
`model/call_interface.py` does not model `_Bool` or an integer narrower than 32
bits, so `compare/call_interface.py` answers `UNKNOWN` and the finding keeps its
binary grade. An old `void` caller reads no result, so any result returned in
registers would be safe; only one that needs a hidden pointer is not.

A comparison of two stripped of headers but carrying debug information grades
the `int` form `BREAKING` too. That is ADR-094 Q3, an open ruling: the proof
needs a header on both sides.

**The fix.** Separate "the new result needs a hidden pointer" from "the new
result's register form is modelled" in `RetShape`, extend the Lean fragment
with that case, and answer `PRESERVED` for a `void` caller when no hidden
pointer appears.
