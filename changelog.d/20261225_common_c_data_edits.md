### Fixed

- **Common edits of C data are judged by what a built client does** — each of
  these edits had a wrong answer, and each keeps `BREAKING` for the sibling edit
  that does break a client:
  - A field placed in reserved bytes, such as `int reserved[4]` that becomes
    `int limit; int reserved[3]`, and a private field that becomes reserved, is
    compared by the bytes it occupies. It is compatible when no other field
    moves and the bytes were reserved.
  - `const` or `volatile` added or removed behind a pointer, in a variable, a
    field, a typedef or a callback type, is a source break and not an ABI break.
  - An object pointer parameter of a C function that becomes `void *`, and a
    `void *` result that becomes a typed pointer, is a risk. The opposite changes
    stay breaks.
  - An exported array declared `tab[]` that gains its bound is compatible, and
    one that loses it is a source break, when the exported object keeps its size.
  - A variable that left the header while the library still exports it with the
    same type and size is a source break, as for a function.
  - `opaque_invariant_broken` for a definition that only became visible is a
    risk. A public function that takes the type by value stays a break.
- **An alignment attribute on a typedef is recorded and compared** — `typedef
  struct {...} t __attribute__((aligned(64)))` is reported as
  `type_alignment_changed` from CastXML, Clang and debug information. It was not
  reported at all.
