### Fixed

- **A private or protected overload that takes calls from a public one is a
  source break.** With `int open(int)` public, a new private `int open(double)`
  makes `open(3.0)` ill-formed, because access is checked after the overload is
  chosen. It was reported as a compatible addition or a risk.
