### Fixed

- **`project history` reports snapshots it cannot compare instead of printing
  a Python traceback** — two adjacent releases dumped under different macros,
  compilers or header sets now end the run with exit `16` and a message naming
  both files, as `compare` does for the same pair. A snapshot written by a
  newer abicheck exits `64` instead of a traceback.
