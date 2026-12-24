### Fixed

- **Moving `typedef struct { ... } *P;` to another line is no longer a changed typedef.**
  Source replay compared Clang's spelling of the unnamed target, which contains its line and
  column, and reported `public_typedef_target_changed` (exit code 2) for an unrelated edit
  above it.
