---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# Some by-value register moves are not judged

Index: [Known gaps](../known-gaps.md)

**Status (2026-12-24): NARROWED.** Each case below is reported as a declined
comparison, with the record's name, when the record's members changed at one size.

`union R { float f; };` passed by value travels in a vector register. With an
`int` member added it travels in a general one, at the same size and offsets.
`compare/value_passing.py` reports that as `value_abi_trait_changed`. Its rules
(`compare/register_conventions.py`) cover x86-64 System V, AArch64, 32-bit Arm
hard-float, 64-bit PowerPC ELFv1 and ELFv2, RISC-V 64, LoongArch 64, s390x,
MIPS n64 and SPARC V9, the 64-bit ones as hard-float.
`tests/test_value_passing_integration.py` checks each against what Clang emits
for about fifty shapes.

Not judged:

- A vector wider than 16 bytes on x86-64, or an aggregate of one. It travels in
  `%ymm` or `%zmm` registers when the caller was built with AVX or AVX-512, and
  in memory otherwise. The same holds for a vector on s390x.
- On SPARC V9 a union with a floating member or a short vector, and on PowerPC
  ELFv1 a union of one floating or vector type: GCC and Clang differ there.
- Any other target, x32 and MIPS n32 among them.
- A half-precision member on 32-bit Arm, RISC-V and LoongArch, where compilers
  differ or an extension decides.
- A named member of an unnamed structure type with several members: the snapshot
  keeps those members without offsets.

i386 and soft-float Arm pass every aggregate the same way, and Windows x64 passes
one of up to 8 bytes in a general register whatever its members are, so nothing
moves there.
