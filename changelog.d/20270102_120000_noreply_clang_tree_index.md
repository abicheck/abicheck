### Changed

- Scans with headers of large C++ libraries are faster. The checks that read
  clang's syntax tree now share one index of it instead of each walking the
  whole tree. Findings do not change.
