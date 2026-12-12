### Fixed

- **A `--header` directory no longer shadows system headers** — a header
  directory nested under an `include/` (or `inc/`) root, such as
  `--header include/svs`, was itself put on the include search path, so a
  package file named like a system header (`svs/cpuid.h`, `pkg/stdint.h`)
  captured `#include <cpuid.h>` and the header parse failed on both the
  castxml and clang frontends. Only the conventional root is inferred now,
  as it already was for a `--header` file. `.abicheck.yml`'s
  `contract.unresolved` error now says to set it with a `kind: contract`
  `--pack`, and the `--pack` help and reference no longer claim that
  `contract.unresolved` needs `--contract`.
