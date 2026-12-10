### Fixed

- Detect changes in the underlying size of C++ unnamed enums with public
  enumerators. Clang and CastXML snapshots preserve the compiler's underlying
  type when available, and older snapshots with an unknown type still compare safely.
