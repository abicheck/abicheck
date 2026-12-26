### Fixed

- **A template member's signature is compared by its types.** In a class template,
  a qualified for an unqualified name, `struct R` for `R`, a `const` on a
  parameter itself, and a template argument equal to its default no longer count
  as a changed signature. `Box<int, int>` for `Box<int>` is also accepted as the
  same type in ordinary functions when the second argument has that default.
