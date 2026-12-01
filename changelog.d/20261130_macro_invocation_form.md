### Fixed

- Clang source replay detects a public macro changing between function-like and object-like forms even when both normalized replacement strings look identical.
- Clang source replay includes constructor initialization and type operands of `sizeof` and `alignof` when comparing public inline bodies.
