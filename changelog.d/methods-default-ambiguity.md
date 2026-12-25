### Fixed

- **A default argument that makes two overloads tie is an API break.** After
  `f(int, int = 0)` joins `f(int)`, every `f(3)` is ambiguous and no longer
  compiles. The comparison reported only the added overload. It now reports
  `overload_ambiguity_introduced` as an API break, also when an existing overload
  gains the default and for members of class template instantiations. A `{}`
  argument that becomes ambiguous stays a risk.
