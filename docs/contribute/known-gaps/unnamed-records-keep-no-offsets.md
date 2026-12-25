---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# An unnamed record keeps no offsets, and a few declarations of one are still read by name

Index: [Known gaps](../known-gaps.md)

**Status (2026-12-25): OPEN.**

`struct { int x; int y; } m;` is stored as the shape of the member `m`: kind, member order, types and bit widths (`RecordType.embedded_aggregates`), the same from CastXML, clang and DWARF. `tests/test_unnamed_declarations.py` checks each kind of edit against the language rule. What is left:

**Not seen (false-clean)**

- The width of an unnamed padding bit-field inside an unnamed record (`struct { int a:3; int :5; int b:4; } m;`). GCC writes no DWARF for it, so no producer records it. The fix is an offset for each member of the shape, which needs a schema change.
- `packed` or `aligned` on an unnamed record, when the outer record keeps its size and offsets. The same offsets would show it.
- CastXML in C omits the members of a named record that is declared inside another one and reached only through a pointer (`struct s { struct in { int a; int b; } *m; };`): the XML has the size of `in` and no `Field`. A reorder in it is not reported from CastXML. clang and DWARF report it.
- A first member added to an unnamed record that had none (`struct { } *m;`, a GNU extension in C), when the outer record keeps its size and offsets: a record without members is stored as "shape not known".
- An unnamed record that only the signature of a callback member mentions (`struct { int a; int b; } (*get)(int);`). No producer joins it to the member, so a reorder in it is not reported.
- C source that spells `struct T` stops compiling when the tag is removed from `typedef struct T {...} T;`. The binary contract is the same and nothing is reported.

**A finding is kept although the types are the same (false-positive)**

- An inline member record that is given a name stays BREAKING when the named record does not provably have the natural layout of its members (a bit-field, an attribute, or a member whose size is unknown): the unnamed side has no offsets to compare with.
- A renamed tag of an incomplete type (`typedef struct A *H;` to `typedef struct B *H;`) stays BREAKING from debug information alone, which cannot say that consumers never see a definition.
- `enum { A, B } k;` that becomes `enum e k;` is BREAKING from clang only: its enum slots carry no ABI fact ([entry](clang-leaves-enum-and-typedef-slots-without-a-type-abi-fact.md)).
- An unnamed constant that becomes an enumerator is matched in both directions. A macro that becomes an enumerator still reports `public_macro_removed`: a consumer's `#ifdef` on the name changes its answer.
