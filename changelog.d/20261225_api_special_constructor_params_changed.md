### Fixed

- **A changed constructor parameter list is one finding.** The sole constructor of a class
  that gains, loses or retypes a parameter is reported as `func_params_changed`, as other
  functions are, instead of a removal and an unrelated addition. The verdict stays
  `BREAKING`.
