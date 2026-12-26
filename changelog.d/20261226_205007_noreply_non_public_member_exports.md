### Fixed

- **A member that becomes private no longer reads as a lost export** — when a
  public method, constructor or static data member moved to a `private:` or
  `protected:` section, a `--depth source` comparison added
  `source_decl_binary_symbol_mismatch` and `source_to_binary_mapping_changed`,
  although the library still exported the symbol. The report now carries only
  the real finding (`method_access_changed` or `var_access_changed`), and the
  L4 coverage line counts such an export as accounted for. The same holds for a
  `friend` function that moves to a non-public section. Facts collected with the
  Clang plugin need a rebuilt plugin.
  The Clang extractor version is now 0.34. Against an L4 baseline stored by
  another extractor version, `compare` withholds the source-replay findings and
  reports `source_fact_coverage_incomplete`; dump the baseline again to get
  them back.
