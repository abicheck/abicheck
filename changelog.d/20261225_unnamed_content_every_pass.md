<!--
A new scriv changelog fragment.
-->

### Fixed

- A change of what an unnamed `struct` or `union` holds is no longer hidden by the comparison that owns another part of it. The members and the resolved type of the slot are now compared together, so `compare` also reports a wider padding bit-field, a `packed` attribute that was added or dropped, a reordered record behind a callback, and a first member of an empty record. A packed unnamed record that gets a name and loses its packing is a break again.
- A type that a public record holds only inside an unnamed `struct` or `union` is part of the public surface: from debug information alone, a break in it was reported as out of the surface.
- A public constant that moves between a macro, an enumerator and a `constexpr` object is one finding again. If its value changes too, the finding is judged by the old form, so an enumerator replaced by a macro with another value is a break.
- `packed` or `aligned(N)` on a member of an unnamed record is reported from clang headers, and `aligned` on a member of an array of unnamed records from debug information alone. Both were clean before when an outer union kept its size.
