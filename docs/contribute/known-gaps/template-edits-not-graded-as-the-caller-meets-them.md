---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# Seven edits of a template are not graded as the caller meets them

Index: [Known gaps](../known-gaps.md).

**Status (2026-12-25): OPEN.** The review of the template family of the API goal
measured each edit with a client compiled on the old header, run with the new
library and compiled again.

| Edit | The caller | The answer |
|---|---|---|
| `extern template struct A<int>;` stays, and the body of a member `auto get()` returns `double` where it returned `int` | the old client reads the wrong register | `template_body_changed`, `COMPATIBLE_WITH_RISK` |
| The `extern template` line goes with the same edit | the same | clang `BREAKING`; CastXML `COMPATIBLE_WITH_RISK` |
| `template<class A> int f(A) noexcept` loses `noexcept` | `int (*p)(int) noexcept = f<int>;` does not compile | clang `func_noexcept_removed`; CastXML `NO_CHANGE` |
| `concept C = sizeof(T) <= 8` becomes `sizeof(T) == 4` | `f(1.0)` does not compile | `concept_constraint_changed`, `COMPATIBLE_WITH_RISK` |
| `#define E explicit(sizeof(T) > 4)` before a constructor template becomes `sizeof(T) > 2` | `Box<int> b = 1;` does not compile | `public_macro_expansion_changed`, `COMPATIBLE_WITH_RISK` |
| `using P = A<T, sizeof(int)>` becomes `A<T, 4>` | nothing changes | `typedef_base_changed`, `API_BREAK` |
| `int f(auto a, auto b)` becomes `int f(auto... a)` | nothing changes | `header_only_function_params_changed`, `API_BREAK` |

**What each fix needs.**

- The records of a deduced result say only `auto`. The Clang AST has the type an
  instance deduced; CastXML has it for an instance it lists. Neither is stored for
  an instance the headers declare `extern`.
- CastXML records no explicit instantiation and no exception specification of a
  template pattern. Its companion Clang pass (`castxml/clang_semantics_join.py`)
  could supply both.
- A bound with `==` narrows a bound with `<=` when its value lies inside. The
  comparison of bounds (`model/constraint_formula.py`) orders two bounds only of
  one direction.
- Clang's JSON omits the condition of `explicit`, so it is read from the header
  text (`extract/headers/clang/conditional_explicit.py`), where a macro is only a
  name.
- The proof that a pack takes every old use (`compare/template_functions.py`) does
  not cover an abbreviated function template.
- A constant argument of a pattern is compared by value only when it is made of
  literals (`extract/headers/clang/constant_arguments.py`). `sizeof(int)` needs
  the target's sizes there.

`false-clean` and `false-break` — five source or binary breaks read as a risk or as
nothing, and two compatible edits read as API breaks.
