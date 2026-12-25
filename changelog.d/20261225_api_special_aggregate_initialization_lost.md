### Fixed

- **The end of aggregate initialization is reported.** A class without constructors that
  gains one, a default constructor included, rejects `Span s = {2, 7}`; that release read
  as compatible when the class kept a default constructor. It is now
  `inline_function_removed` (`API_BREAK`), unless a constructor takes the same values in the
  same places. Unions, and classes with public base classes (C++17), are included. Leaving out
  the braces of a member that is an aggregate itself counts too, and in headers read as C++20
  every constructor the class declares ends the aggregate.
- **A default argument no longer removes a default constructor (Clang).** Once a header wrote
  `S(P p = P())`, the implicit `P()` was reported as `inline_function_removed`.
