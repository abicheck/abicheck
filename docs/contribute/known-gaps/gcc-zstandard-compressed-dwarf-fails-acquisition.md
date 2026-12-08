---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# GCC Zstandard-compressed DWARF fails acquisition

GCC 14.2 with GNU binutils 2.44 emits debug sections with
`SHF_COMPRESSED` and the `ELFCOMPRESS_ZSTD` codec when requested with
`-gz=zstd`. GNU readelf reads the sections. Abicheck's DWARF-only comparison
fails during snapshot acquisition with `Unknown compression type: 0x2`.
The result is an error rather than a compatibility judgment.

In the AbiForge fixture, independent copies decompressed with GNU
`objcopy --decompress-debug-sections` recover both `type_field_offset_changed`
findings for inline DWARF. The retained client reproduces the offset change
before and after decompression. The adjacent [split-DWARF gap](gcc-split-dwarf-sidecars-leave-offset-changes-undetected.md)
also applies to decompressed skeletons.

Reproduce the fixture and its controls with
`python -m abiforge.run.compiler_split_dwarf /tmp/split-dwarf.json --artifacts`.

Index: [Known gaps](../known-gaps.md)
