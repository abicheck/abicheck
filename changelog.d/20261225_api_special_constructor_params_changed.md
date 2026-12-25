### Fixed

- **A changed constructor parameter list is one finding.** The sole constructor of a class
  that gains, loses or retypes a parameter is reported as `func_params_changed`, as other
  functions are, instead of a removal and an unrelated addition. The verdict stays
  `BREAKING`.
- **A function whose old symbol the library still exports is not a replaced one.** When
  `T(int)` becomes `T(long)` and the new library still exports every symbol of `T(int)`,
  built clients keep working, so the removal is an API break beside the addition. This
  holds for constructors with both header backends. A constructor that lost only its
  base-object symbol (`C2`) is an ABI break; it was graded by `C1` alone.
