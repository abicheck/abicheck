### Fixed

- Exported data or TLS variables that stop sharing storage are now reported as
  `exported_object_alias_changed` (`BREAKING`) for Linux ELF libraries of every
  architecture. Only 64-bit x86 libraries were checked, so an i386 or AArch64
  library with this break was called `COMPATIBLE`.
