### Fixed

- Linux x86-64 ELF comparisons detect incorrect receiver adjustments in
  secondary virtual methods and destructors when both binaries contain
  a verified direct thunk for the same slot.
