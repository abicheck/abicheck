### Fixed

- A rebuild that moves a by-value `__m256` or `__m512` between a register and memory (`-mavx`, `-mavx512f`, `-march=`) is now reported as `value_abi_trait_changed` on x86-64, x32, i386 and, for Clang, Windows. The place is read from the switches each unit records. When they are not recorded, or the place cannot be decided on one side, the JSON report lists the function as declined. A function only one side has a place for, such as against an older baseline, is not compared and not listed. DWARF does not record a `target` attribute on a function, so such a function is judged by the switches of its unit and can be reported although it did not move.
- The compiler switches Clang records for Apple targets (`DW_AT_APPLE_flags`) are now read.
- Clang units built with `-g1` or `-gline-tables-only` and recorded switches are now disclosed as reduced debug info. They were read as complete.
- When the DWARF line table does not name a declaration's file, the snapshot now records the limitation. A directory index past the table is no longer taken for the compilation directory.
- Clang 14 to 17 units in DWARF 4 that record their switches now state the default alignment of records, so an added or removed `_Alignas` is reported there. It stays unknown with `-gstrict-dwarf` and for variables.
- A comparison without headers no longer stops with `SemanticIrAuthorityError` when one side leaves a typedef undefined and a record name has several definitions.
- When a record name has several definitions, its alignment now comes from the definition compared. A record could be reported as packed, or not, depending on the link order.
- A changed aggregate that moves between registers is now reported for x32, AArch64 ILP32, RV32 hard float, MIPS n32 and 31-bit s390 libraries. These targets were stated as not decided.
- A function returning a structure from an s390x library is no longer reported as returning it in another register. s390x always returns a structure in memory.
- The place of a wide vector is read only from the unit that defines the function. A caller rebuilt with another `-mavx` setting no longer reports a change in a library function it only declares.
- A wide vector after other floating or vector parameters is placed by the registers those take, not by its position.
- Split DWARF 5 files (`.dwo`, `.dwp`) written by GCC 7 and 8 are now read. Their string offsets table has no header, and the dump stopped with "string index N is outside .debug_str_offsets".
- GCC 7 units in DWARF 4 now state the default alignment of records, with the same limits.
- `-flto` debug info that GCC 7 and older write at link time is now disclosed as reduced. It has no base classes, template arguments, `_Atomic` or variable argument lists. Against a build by a newer compiler, their absence was reported as breaking changes.
- A pointer to a member function in such a library is now shown as `int (T::*)(int)`, not as an unnamed structure.
- A typedef of an atomic type, such as `atomic_int`, no longer reads as changed between a build in DWARF 4 or older and one in DWARF 5.
- With GCC 8 `-flto`, a constructor or destructor without code is no longer reported as an added function (`_ZN1TC4Ev`).
- Clang 21 units built with `-g1` that hold a virtual table are now disclosed as reduced debug info. They were read as complete, and functions appeared to lose their parameters and return types.
- A library built by Clang 8 with `-gdwarf-5 -g1` is read. Its units use an
  address table without naming it, and the scan failed with "needs
  DW_AT_addr_base".
- With `-fdebug-types-section`, GCC writes a typedef of an atomic type as a base
  type of that name. `_Atomic` is no longer added to it a second time, and the
  typedefs GCC leaves out are not reported as removed.
- A changed typedef of an atomic type is reported when both libraries have the
  typedef and only one build can write `_Atomic`. It was dropped from both.
- Text inside an argument Clang records, as in `-D NOTE=hi\ -mavx`, is no longer read
  as a switch, and `-mavx256-split-unaligned-load` no longer counts as AVX.
- A unit whose functions take only `void *` is no longer taken for one built
  with `-g1` when GCC does not record its switches.
- Malformed qualifier chains no longer hang the scan, and an address index past
  the end of its table is no longer read from the next one.
- Where a function takes a wide vector is stored apart from the value-passing
  traits, so an earlier release that reads a snapshot written by this one
  reports no change of its own.
