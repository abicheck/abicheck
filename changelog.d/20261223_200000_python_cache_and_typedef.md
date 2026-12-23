### Fixed

- **A changed `.pyi` stub or module file name is no longer hidden by the snapshot cache.**
  The cache is keyed by the binary's bytes, but a Python module's API comes from the stub
  beside it and its ABI tag from its file name. A second run over the same binary could
  report the old stub or tag, so a removed Python function went unreported. A cache hit now
  reads both again.
- **Moving `typedef struct { ... } *P;` to another line is no longer a changed typedef.**
  Source replay compared Clang's spelling of the unnamed target, which contains its line and
  column, and reported `public_typedef_target_changed` (exit code 2) for an unrelated edit
  above it.
