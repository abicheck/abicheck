---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# Five edits of a C++ name are not graded as the caller meets them

Index: [Known gaps](../known-gaps.md).

**Status (2026-12-25): OPEN.** The review of the names family of the API goal
measured each edit with a client compiled on the old header, run with the new
library and compiled again.

| Edit | The caller | The answer |
|---|---|---|
| `struct D : B { int f(long); };` gains `using B::f;`, which brings `f(int)` | `D().f(1.5)` is ambiguous | `overload_added`, `COMPATIBLE_WITH_RISK` |
| `struct V { int a; };` becomes `struct V { int a = 1; };` | `union U { V v; int i; };` has no default constructor | `field_default_initializer_changed`, `COMPATIBLE` |
| `inline int g(int v) { ... }` becomes `int g(int v);` and nothing exports `g` | the rebuilt caller does not link | `func_lost_inline` and `public_not_exported`, `COMPATIBLE_WITH_RISK` |
| `a::S` becomes `b::S` behind `namespace a { using namespace b; }` or `namespace a = b;` | nothing changes | `type_removed`, `API_BREAK` |
| `class O { struct I { int k; }; public: static I &r(); };` deletes the copy constructor of `I` | `auto i = O::r();` does not compile | CastXML `API_BREAK`; clang `func_added` and `inline_body_changed`, `COMPATIBLE_WITH_RISK` |

**What each fix needs.**

- An added overload is a risk by the taxonomy, because which call becomes
  ambiguous depends on its arguments. A stronger grade needs the conversions
  between the two parameter lists (`compare/overload_ambiguity.py` ranks them
  for overloads that a class declares itself).
- Neither header backend records whether a default constructor is trivial. The
  `special-members` row says only that it is implicit.
- `public_not_exported` is a risk because the header can belong to more than one
  library. The old side proves less than it seems to: an inline function had no
  export to lose.
- Clang lists no implicit members, and its `special-members` row covers public
  classes. A row for a private class needs the test CastXML makes (`_handed_out` in
  `extract/headers/castxml/location.py`), or it reports classes no caller meets.
- A using-directive and a namespace alias need the whole lookup of the old scope,
  as `compare/short_names.ScopeLookup` does for inline namespaces.
  `compare/reexported_names.py` reads aliases and using-declarations of one name
  only.
