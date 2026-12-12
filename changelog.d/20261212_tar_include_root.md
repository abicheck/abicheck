### Fixed

- `compare` of two binary release tarballs (`.tar.gz`, `.tar.xz`, `.tar.zst`, …)
  now analyses the headers they ship: the release workflow detects the `include/`
  directory at the archive root or under its single top-level directory and
  adds it, beside any `-H`, both to the header tree and as the `#include` search root, so
  a header's nested `#include "pkg/sub/x.h"` resolves. Previously such
  comparisons ran ELF-only and could pass with no AST coverage.
