### Fixed

- Linux x86-64 L2 detects changes to public C `long double` parameters and
  returns caused by storage-width or floating-point mode options. Header
  facts distinguish padded x87 and IEEE binary128 types of equal size. The
  same check covers complex long double parameters and returns, whose calling
  convention differs from a real scalar.

- Retyping a retained flexible array member now reports a field ABI change
  even when the fixed-size record layout stays the same.
- Flexible arrays of C callback pointers now retain their element signature
  and recognize equivalent unspecified and GNU zero bounds. Renaming the
  member keeps an element signature change visible.
- L2 resolves direct C23 `typeof` and `typeof_unqual` expressions in
  returns, parameters, fields and exported objects. It detects changes to the
  resolved type even when the expression text stays the same. Nested pointer
  declarators in function signatures and exported data keep the compiler-
  resolved type, as do typedef targets.
- CastXML snapshots retain an explicit cross target when the emulated
  compiler cannot accept the parser's target flag.
- Vector-size expressions no longer appear as renamed declarations or
  opaque handles in C ABI reports.
- Cross-target dependency scans can follow the actual build artifact outside
  the sysroot.
- ABI Forge exercises Linux x86-64 C ABI differences with
  compiler and loader witnesses and checks live and stored L2 results.
- On SysV x86-64, L2 reports a compatibility risk when the signedness of plain
  `char` changes in a public C function signature, an exported object or a
  reachable record field, including through typedef chains.
- On SysV x86-64, comparisons with `--follow-deps` report when a provider
  drops a mandatory GNU version that a retained import still requires.
  This includes weak bindings, sectionless transitive dependencies, and a
  provider reached through the requested name with a different SONAME.
