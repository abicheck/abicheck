### Changed

- ADR-096 surface coverage records a weak ELF symbol of a stdlib/runtime
  class template instantiated over the library's types (for example
  `std::shared_ptr<impl>`'s destructor) as out of scope, with reason
  `dependency_template_instantiation`, instead of as an unexplained
  surface difference. A strong (explicitly instantiated) copy, and any
  `std::` symbol of a C++ runtime library, stay in scope.
