### Fixed

- **Zstandard-compressed debug sections no longer fail the dump.**
- **A stripped copy compared with its own debug build** no longer reports RTTI,
  vtable, constructor-variant or type changes, on ELF and on PE.
- **A by-value aggregate that changes register file at the same size is
  breaking** — a union of a `float` that gains an `int` moves from a vector to a
  general register. Each function that takes or returns it is now
  `value_abi_trait_changed`, on x86-64, AArch64, 32-bit Arm hard-float, PowerPC
  ELFv2, RISC-V 64, LoongArch 64 and s390x, from DWARF and from headers.
- **A record alignment raised by a member** (`_Alignas(64) char a[64]`) is
  `type_alignment_changed` from DWARF. When one side's debug info leaves the
  alignment open, the report says so and assurance is partial.
- **A bit-field no longer moves between DWARF 4 and DWARF 5** builds of the same
  source.
- **Member offsets given by a DWARF expression** are evaluated for every
  arithmetic, logical and stack operation.
- **Debug info that only describes code linked into a library**, such as a MinGW
  C runtime, is no type evidence for its exports: the result is `UNCONFIRMED`.
- **`base_class_access_narrowed` from DWARF alone** is a risk, not a source
  break, like the other source-level facts a binary-only run observes.
- **Home directory redaction** replaces the directory itself only: with the home
  `/root`, `/tmp/rooted` is no longer stored as `/tmp/~ed`.
- **`-gsimple-template-names`**: a null character argument is spelled `'\x00'`, as
  Clang spells it in full names.
- **Corrupt DWARF** no longer reads as missing types: a compilation unit whose
  entries end early, or a reference that names nothing in its own unit, fails the
  dump.
- **By-value aggregates** that move to other registers at an unchanged size are
  reported on MIPS n64, SPARC V9 and PowerPC ELFv1 too. Where no rule decides the
  move, the report lists the record as a declined comparison.
