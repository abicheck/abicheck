### Fixed

- **The end of aggregate initialization is reported.** A class without constructors that
  gains one, a default constructor included, rejects `Span s = {2, 7}`; that release read
  as compatible when the class kept a default constructor. It is now
  `inline_function_removed` (`API_BREAK`), unless a constructor takes the values.
