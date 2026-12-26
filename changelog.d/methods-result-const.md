### Added

- **A class returned as `const`, or no longer as `const`, is reported.** The
  symbol and the call stay the same, so `func_return_changed` is a source break
  when `const` is added (`get().change()` stops compiling) and a risk when it is
  removed. It was no change, or a binary break when an alias spelled the class.
