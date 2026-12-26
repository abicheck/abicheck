### Fixed

- **The Clang backend reads a result type through an inherited typedef.** With
  `long` as the base's `Num` and `int` as the namespace's, `Num get()` in a derived
  class was read as `int`. Its change to `int` was reported as a risk, although it
  changes the register the caller reads. It is now `func_return_changed`.
