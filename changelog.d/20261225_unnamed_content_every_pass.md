<!--
A new scriv changelog fragment.
-->

### Fixed

- A change of what an unnamed `struct` or `union` holds is no longer hidden by the comparison that owns another part of it. The members and the resolved type of the slot are now compared together, so `compare` also reports a wider padding bit-field, a `packed` attribute that was added or dropped, a reordered record behind a callback, and a first member of an empty record. A packed unnamed record that gets a name and loses its packing is a break again.
- A type that a public record holds only inside an unnamed `struct` or `union` is part of the public surface: from debug information alone, a break in it was reported as out of the surface.
