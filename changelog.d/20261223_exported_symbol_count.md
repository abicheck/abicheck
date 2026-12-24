### Fixed

- **The exported-symbol total is the library's own.** `old_symbol_count`, the
  denominator of `binary_compatibility_pct` and `affected_pct` in every format
  and of the HTML headline's "/ N exported symbols", counted ABI-visible
  declarations. Implicit class members the compiler never emits were counted,
  and vtables and typeinfo were not. It now counts the distinct symbols of the
  old side's export table whenever that table was completely read. Percentages
  change for such libraries; verdicts and exit codes do not.
