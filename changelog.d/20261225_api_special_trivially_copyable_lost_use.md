### Fixed

- **`trivially_copyable_lost` is a break only where a value crosses a call.** When the
  headers of both releases show that the class is still passed as before (only assignment
  became non-trivial), or that no function takes or returns it by value or as an array,
  the finding is `COMPATIBLE_WITH_RISK` and says why. Without that evidence it stays
  `BREAKING`.
