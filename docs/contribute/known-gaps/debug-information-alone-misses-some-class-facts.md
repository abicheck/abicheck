---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# Debug information alone misses some class facts

Index: [Known gaps](../known-gaps.md).

**Status (2026-12-25): OPEN.** Two facts that `compare` reads from headers are
not in the debug information, so a comparison without headers answers
differently. Both are limits of the evidence, not of a detector.

**A class known only by a declaration.** GCC writes the full description of a
polymorphic class where it emits the vtable. For an interface class without a
key function in the library, the library's debug information holds only
`DW_AT_declaration`: no bases, members or virtual functions.

```cpp
struct M : P, S { virtual int t() = 0; };                           // old
struct M : P, S { int s() override { return 3; } virtual int t() = 0; };  // new
```

`M::s` overrides a virtual of the non-primary base `S`, so it gets a slot in the
primary vtable (Itanium C++ ABI 2.5.2) and `M::t` moves. With headers `compare`
reports `type_vtable_changed` and the verdict is `BREAKING`. Without them it
reports nothing.

**A `final` class.** DWARF has no attribute for `final`. A virtual appended to a
class that was already final, whose vtable the library emits, cannot reach an
existing client. With headers the verdict is `COMPATIBLE_WITH_RISK`; without
them it is `BREAKING`, because an unknown finality must not soften the finding.

**What would close it.** For the first case, report that a class reached from
the exported interface has no definition in the debug information, so that the
run does not read as complete. The second case needs the headers.
