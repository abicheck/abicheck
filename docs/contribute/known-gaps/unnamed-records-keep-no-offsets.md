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

`struct { int x; int y; } m;` is stored as the shape of the member `m`: kind, member order, types and bit widths (`RecordType.embedded_aggregates`), the same from CastXML, clang and DWARF. What each producer resolved the slot to (`AbiSnapshot.resolved_slot_types`) is compared beside it, so a padding bit-field, `packed`, a callback's own record and a record that had no members are seen as well; `compare/unnamed_layout.py` says which of the two answers. `tests/test_unnamed_declarations.py` checks each kind of edit against the language rule. What is left:

**Not seen (false-clean)**

- `#pragma pack` or `aligned` without a value on an unnamed record, from clang headers alone, when the outer record keeps its size and offsets. The clang AST does not print the value of either, so the slot is left unresolved. CastXML states the size and alignment, DWARF the offsets.
- CastXML in C omits the members of a named record that is declared inside another one and reached only through a pointer (`struct s { struct in { int a; int b; } *m; };`): the XML has the size of `in` and no `Field`. A reorder in it is not reported from CastXML. clang and DWARF report it.
- C source that spells `struct T` stops compiling when the tag is removed from `typedef struct T {...} T;`. The binary contract is the same and nothing is reported.

**A finding is kept although the types are the same (false-positive)**

- `aligned(8)` that states what a pointer or a `double` inside an unnamed record has anyway, or `aligned(N)` that repeats a record's own alignment, from clang headers alone: the attribute is part of the text there, and only an alignment that every target gives is left out.
- An inline member record that is given a name stays BREAKING when the named record does not provably have the natural layout of its members (a bit-field, an attribute, a member whose size is unknown, or another unnamed record inside), or when the slot of the unnamed one was not resolved.
- A renamed tag of an incomplete type (`typedef struct A *H;` to `typedef struct B *H;`) stays BREAKING from debug information alone, which cannot say that consumers never see a definition.
- `enum { A, B } k;` that becomes `enum e k;` is BREAKING from clang only: its enum slots carry no ABI fact ([entry](clang-leaves-enum-and-typedef-slots-without-a-type-abi-fact.md)).
- An unnamed constant that becomes an enumerator is matched in both directions. A macro that becomes an enumerator still reports `public_macro_removed`: a consumer's `#ifdef` on the name changes its answer.
