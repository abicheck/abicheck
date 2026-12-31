### Added

- **AMD64 SysV return checks** now report lost RBP and R12–R15 alongside RBX for supported straight-line ELF functions, including combinations with balanced register saves and restores.
- **C++ parameter passing** can now be compared across a header snapshot and a DWARF snapshot on SysV AMD64 when both establish the same exported parameter and record identity. An explicit binary depth still excludes headers.

### Fixed

- Normalize nested value parameters emitted by Clang 22 and recognize time aliases in MinGW-w64 system headers. Source graph edges now match Windows project paths after home-directory expansion.
