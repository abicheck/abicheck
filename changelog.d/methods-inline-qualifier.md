### Fixed

- **A changed `const`, `static` or reference qualifier on an inline member is an
  API break, not an ABI break.** The library exports no symbol for the member, so
  an old client carries its own copy.
