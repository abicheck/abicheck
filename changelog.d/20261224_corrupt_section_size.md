### Fixed

- An ELF file whose section header claims an impossible size is reported as a failed read. It ended the command with a `MemoryError` traceback.
