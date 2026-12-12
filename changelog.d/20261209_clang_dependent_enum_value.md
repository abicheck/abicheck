### Fixed

- Preserve explicit Clang class-template specializations when an enum
  argument's type comes from an earlier type parameter, as in
  `template<class T, T Value>`.
