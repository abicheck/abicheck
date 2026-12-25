### Fixed

- **A type respelled another way is no longer a change** — a result, parameter,
  field, variable or alias written `n::L` instead of `L`, through a plain
  typedef, a `using` alias, an alias template, a member alias, `uint8_t` for
  `unsigned char`, or with a default template argument spelled out gives no
  finding in the CastXML, Clang and DWARF lanes. Each producer now records the
  type a slot names with every alias resolved (`abicheck.resolved_slot_types`),
  and one comparison seam reads it. A typedef that carries `aligned` or another
  layout attribute records nothing and keeps the finding.
- **Two types under one spelling are reported** — `A::T` against `B::T`, a
  trait's `::type` that changed, and `decltype(f())` over a changed function
  were read as unchanged where only the last name was compared. A changed
  parameter no longer hides behind a neighbour that was only respelled.
- **An alias of a pointer to, or an array of, an unnamed record compares the
  members** — `typedef struct {...} *H;` reports a swapped or retyped member,
  and neither the header's directory nor its line is part of the type.
- **CastXML no longer hides a callback behind a convention macro** —
  `typedef CB int (*cb_t)(int);` with `#define CB __attribute__((ms_abi))` was
  left out of the document, so a changed parameter read as no change.
- **Smaller corrections in the same slots** — a base virtual respelled with a
  trailing return type keeps its overrides in the Clang lane; `T d[0]` equals
  `T d[]`; an enum field against its integer type is judged alike in every lane;
  a callback field's `const` belongs to its parameter, not to the field; and a
  bit-field that shares an occupied byte is not said to depend on packing.
