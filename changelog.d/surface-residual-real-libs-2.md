### Changed

- The unexplained-surface measurement (ADR-096, `assurance.unclassified_surface`)
  no longer reports as unexplained: hidden, unexported declarations from a
  dependency's or internal header; inline template instances the library
  stopped or started emitting; a reworded deprecation message; bare-name
  typedef index collisions with standard-library member typedefs. Each is
  counted as out of scope with its reason. RPATH/RUNPATH findings and
  `func_params_changed` (for the function's new mangled symbol) now explain
  the differences they describe. Measured on thirteen more released
  libraries: 198 unexplained differences down to 12.
