---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# Some equal header values are still compared by their spelling

Index: [Known gaps](../known-gaps.md).

**Status (2026-12-25): OPEN.** Clang evaluates every public integral, `bool`
and enumeration constant (`extract/headers/clang/integral_constant_probe.py`),
and a template default is recorded as its folded value or the type its alias
names (`template_default_values.py`). What remains is compared as text, so an
equal respelling reads `API_BREAK`:

- A constant of class type: `constexpr Pair p{4};` and `constexpr Pair p{2 * 2};`.
- An alias inside a compound type default: `class T = I *` with `using I = int`
  and `class T = int *`. Only an alias that is the whole default is resolved,
  because clang's JSON carries a desugared spelling only there.
- A dependent default other than the standard `_t` and `_v` shorthands: a
  project's own `my_enable_t<...>` and the member it names.
- A default *argument* (`p = 0` and `p = nullptr`). This one is graded
  `COMPATIBLE`, so it changes no verdict.

Two facts are not read, so a change of them is not reported as one change:

- A `constexpr` constructor has no symbol in CastXML's output, so its lost
  `constexpr` lowers assurance there instead of producing a finding.
- The macro inventory names upper-case macros with an integer literal up to
  32767. A constant that becomes any other macro still reads as removed.

**The fix.** Evaluate class-type constants member by member through the same
probe, and spell a compound type from clang's type tree instead of its text.
