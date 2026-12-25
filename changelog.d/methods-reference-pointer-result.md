### Fixed

- **A result that changes between `T &` and `T *` is an API break, not an ABI
  break.** The ABI returns both as the same address in the same register, so an
  old binary keeps working and only source that uses the result stops compiling.
