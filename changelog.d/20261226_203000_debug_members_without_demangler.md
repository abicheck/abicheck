### Fixed

- The class members read from debug info no longer depend on whether the machine has
  a C++ demangler. Without one, the results of inline members, constants, private
  nested types and library-only classes were left out of the snapshot.
