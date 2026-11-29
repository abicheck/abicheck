### Fixed

- C and C++ enum comparisons now report each removed and added enumerator when several changed names share a value and the rename is ambiguous.
- GCC header comparisons now detect changes to `va_list` parameters and C++ dynamic exception specifications. Reordering the allowed exception types preserves the contract.
- CastXML header comparisons now recover GNU `nonnull` and `returns_nonnull` contracts from preprocessed declarations, including macro-expanded parameter indices.
- DWARF comparisons detect changes in plain `char` signedness from the compiler's type encoding, including Clang builds that omit compiler switches from debug metadata.
- Optimized DWARF comparisons retain a GNU-unique local static's binding transition when the containing function was inlined and there is no header provenance.
- GCC packed C bit-field comparisons use the compiled offsets and record size when CastXML and DWARF agree on the full member sequence and types.
- Snapshot comparisons now report the removal of a named MinGW DLL export even when its spelling matches an ELF runtime-symbol filter. A client linked through the old import library can depend on that exact export.
- CastXML comparisons now recognize equivalent qualified typedef targets, such as a const pointer written directly or through a pointer alias.
