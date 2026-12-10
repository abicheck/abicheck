### Changed

- ADR-096 surface coverage records the addition or removal of a weak ELF
  symbol whose owning class is a stdlib/runtime class template
  instantiation (for example `std::shared_ptr<impl>`'s destructor or
  `std::vector<int>::size`) as out of scope, with reason
  `dependency_template_instantiation`, instead of as an unexplained surface
  difference. The rule reads the symbol's owning class, not its template
  arguments. A change to a retained symbol's fields, a strong (explicitly
  instantiated) copy, a non-template stdlib class such as `std::exception`,
  and any `std::` symbol when either side is a C++ runtime library (by file
  name or SONAME) stay in scope.
