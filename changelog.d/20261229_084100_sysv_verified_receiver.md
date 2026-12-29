### Fixed

- Linux x86-64 ELF comparisons detect incorrect receiver adjustments in
  secondary virtual methods and destructors when both binaries contain
  a verified thunk for the same slot, including thunks that jump through
  the procedure linkage table.
