### Fixed

- `compare` no longer reports `toolchain_flag_drift`, `vector_abi_changed` or `wchar_model_changed` when one build's DWARF producer string records no command line (clang, or gcc with `-gno-record-gcc-switches`): a flag absent there was unrecorded, not removed or added. Knowledge-pack predictions read from those findings no longer claim such a flag change either. A side whose producer string carries no switch and from which no flag was parsed is treated as saying nothing about its flags.
