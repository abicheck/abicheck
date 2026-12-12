### Fixed

- `compare` of two binary release tarballs (`.tar.gz`, `.tar.xz`, `.tar.zst`, …)
  now analyses the headers they ship: `TarExtractor` detects the `include/`
  directory at the archive root or under its single top-level directory and
  uses it both as the public header tree and as the `#include` search root, so
  a header's nested `#include "pkg/sub/x.h"` resolves. Previously such
  comparisons ran ELF-only and could pass with no AST coverage.
