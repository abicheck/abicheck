### Added

- **AMD64 SysV return checks** now report lost RBP and R12–R15 alongside RBX for supported straight-line ELF functions, including combinations with balanced register saves and restores. They also detect a missing EMMS after register-only MMX PXOR or MOVQ and report newly lost components even when the old function already violated another preservation rule.
- **C++ parameter passing** can now be compared across a header snapshot and a DWARF snapshot on SysV AMD64 when both establish the same exported parameter and record identity. An explicit binary depth still excludes headers.

### Fixed

- **Mach-O comparisons** distinguish shared writable object addresses from separate objects, retain Darwin C and C++ linkage names across header joins and check changes to C++ argument transport and RTTI. Old snapshots without address evidence leave alias identity unknown.
- **CastXML** no longer assigns a C assembler label to a same-named constructor. Clang evidence can recover a unique ellipsis-only constructor omitted from the export table.

- **GCC C bit-fields** retain their compiled unsigned representation when a matching public header is added to DWARF. A producer flag alone cannot override an explicitly signed field.

- Normalize nested value parameters emitted by Clang 22 and recognize time aliases in MinGW-w64 system headers. Source graph edges now match Windows project paths after home-directory expansion.
- **MinGW x86-64** comparisons now use direct exports and matching header and debug evidence for C data definitions and ignored integer results. C++ checks account for fixed covariant return adjustments and distinguish MinGW layout rules from MSVC. Windows thread macros respect the compiler target and known MinGW thread model.
