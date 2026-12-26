### Fixed

- `sizeof(T) <= 8` that becomes `== 4`, and any bound that rejects a size it
  admitted, is reported as a tightened constraint.
- An `explicit(...)` condition in a macro that rejects a conversion is an API break.
- With the CastXML backend, a function template that loses `noexcept` is reported.
- `sizeof(int)` written as `4`, and `f(auto, auto)` rewritten as `f(auto...)` or with
  named template parameters, are no longer reported as breaks.
