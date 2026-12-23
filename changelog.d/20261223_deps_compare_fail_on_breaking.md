### Fixed

- **`mode: deps-compare` honours `fail-on-breaking: false` for an ABI break.**
  The input only waived a WARN. A dependency stack that would not load still
  always fails the step.
