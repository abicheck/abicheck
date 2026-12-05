### Changed

- **`compare` no longer starts one `c++filt` per symbol** — every mangled
  name of both snapshots is demangled in one batch before the detectors run,
  and `qualified_name_table` batches its own names too. Without the optional
  `cxxfilt` module, the L0 export check of a 2,500-class library started
  7,500 `c++filt` processes; a stored-snapshot compare of two 190 MB
  snapshots went from 43–45 s to 32–34 s with the same findings.
