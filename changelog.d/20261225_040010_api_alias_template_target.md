### Fixed

- A retargeted alias template is an API break, not an ABI break, only when no exported function, variable, record or template of the library is declared with it, or when the comparison shows the target substituted there. A function returning `V<int>`, a parameter of an `extern "C"` function and a variable keep the ABI break. Such an alias is also no longer taken for an opaque handle (`handle_type_changed`).
