### Fixed

- **Zstandard-compressed debug sections no longer fail the dump.**
- **A stripped copy compared with its own debug build** no longer reports RTTI,
  vtable, constructor-variant or type changes, on ELF and on PE.
- **Member offsets given by a DWARF expression** are evaluated for every
  arithmetic, logical and stack operation.
