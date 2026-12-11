### Changed

- The knowledge pack's rules are now witnessed on gcc 10–14 and clang 14–19 (one abiforge probe run per compiler version), not only gcc 13 and clang 18. A library built by any of those versions gets `toolchain_scope: "witnessed"` in `compare` predictions and causes and in the `--no-baseline` hazard lint; other versions of those families read `extrapolated` (ADR-098 D8).
