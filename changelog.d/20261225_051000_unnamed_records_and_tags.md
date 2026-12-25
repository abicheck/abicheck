### Fixed

- **`dump` no longer crashes on the C tagged union** — a struct whose anonymous
  union or struct holds an unnamed struct or enum member can be stored again
  from CastXML headers.
- **Edits inside unnamed records are found wherever the record stands** — in an
  anonymous union or struct, an array, a flexible array, behind a pointer or
  behind `typedef struct {...} *P;`. CastXML, clang and DWARF now record the
  same shape for each of them.
- **Naming a tag is not a new type** — adding, removing or renaming the tag of
  `typedef struct {...} T;`, or naming an inline member record, no longer reads
  BREAKING when the declared layout is the same. A renamed tag is a source
  break.
- **An unnamed type is not identified by its position in the header** — with
  the clang frontend, an unchanged unnamed member, variable or
  `typedef struct {...} *P;` read as a type change when the header moved or
  another unnamed type was added before it.
- **Renamed members of unions and of unnamed records are renames** —
  `field_renamed` instead of a removed and an added member.
- **Constants of unnamed enums are followed** — into an enum that is the type
  of a bit-field or nested member, also in debug information, and across a
  change of `enum { A = 1 };` to a named enum, a typedef or a macro. A changed
  value is BREAKING and an unchanged one is not a removal.
