### Changed

- The knowledge pack's rules are now witnessed on gcc 10.5.0–14.2.0 and clang 14.0.6–19.1.1 (one abiforge probe run per compiler version; the `-fabi-version` rule on gcc only, since clang rejects the flag), not only gcc 13 and clang 18. A library built by a version inside those spans gets `toolchain_scope: "witnessed"` in `compare` predictions and causes and in the `--no-baseline` hazard lint; a version of those families outside them reads `extrapolated` (ADR-098 D8).
