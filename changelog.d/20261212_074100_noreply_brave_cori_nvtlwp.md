### Added

- **Knowledge pack: plain `char` signedness rule (ADR-098).** A new witnessed
  rule, `abi.funsigned-char.char-sign`, covers `-funsigned-char` /
  `-fsigned-char` on gcc 10–14 and clang 14–19. When build data or the DWARF
  producer strings show the flag changed, the compare report predicts
  `char_signedness_changed`, says whether it was observed, and gives a remedy.
  abiforge's witness gained a run-time value probe for effects that keep every
  size. Report-only: findings, verdict and exit code are unchanged.
- **Knowledge pack: `-fno-rtti` rule (ADR-098).** Rule
  `cxx.fno-rtti.typeinfo-exports`, witnessed on gcc 10–14 and clang 14–19,
  predicts the loss of a polymorphic class's `_ZTI`/`_ZTS` typeinfo exports
  (`var_removed_elf_only`) when build data shows RTTI turned off, and names the
  consumer outcome (load failure) and a remedy. Report-only.
