### Fixed

- **Overload ambiguity through a default argument compares the types that the
  names mean.** Adding `f(q::T, int = 0)` next to `f(p::T)` is no longer an API
  break. Adding a static overload, one that takes `int` next to `int &`, or one
  that ends in an ellipsis is now reported. A tie that only some calls hit is a
  risk.
