### Fixed

- Retyping a retained flexible array member now reports a field ABI change
  even when the fixed-size record layout stays the same.
- Flexible arrays of C callback pointers now retain their element signature
  and recognize equivalent unspecified and GNU zero bounds.
- L2 recognizes equivalent scalar return types written with C23
  `typeof_unqual` and reports actual scalar-width changes.
- CastXML snapshots retain an explicit cross target when the emulated
  compiler cannot accept the parser's target flag.
- Vector-size expressions no longer appear as renamed declarations or
  opaque handles in C ABI reports.
- Cross-target dependency scans can follow the actual build artifact outside
  the sysroot.
- ABI Forge exercises Linux x86-64 C ABI differences with
  compiler and loader witnesses and checks live and stored L2 results.
