### Changed

- A cold `abicheck dump` on Linux now writes its snapshot-cache entry in a forked child while it writes the output file, so the two encodes overlap instead of running one after the other (14 s → 11 s on `libclang-cpp.so.18`). The entry is byte-for-byte the same. Set `ABICHECK_BACKGROUND_CACHE_WRITE=0` to write inline.
