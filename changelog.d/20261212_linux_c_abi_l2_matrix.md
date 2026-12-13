### Fixed

- Linux x86-64 L2 detects changes to public C `long double` parameters and
  returns caused by storage-width or floating-point mode options. Header
  facts distinguish padded x87 and IEEE binary128 types of equal size. The
  same check covers complex long double parameters and returns, whose calling
  convention differs from a real scalar. The checker also observes format
  changes in exported data and reachable fields when size stays fixed.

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
  L2 also reports a retained unversioned import that loses its provider in
  a fully resolved dependency graph.
- On the Clang SysV AMD64 C profile, L2 reports wide vector register
  transport changes caused by AVX and AVX-512 options.
- Plain char signedness checks also cover array elements and ordinary
  callback types exposed through C declarations.

- Dependency comparisons also check retained versioned symbols whose GNU
  version node remains and report when a retained unversioned import binds to
  a different provider in the resolved closure.
- Wide-vector checks cover single-vector aggregate calls, named variadic
  arguments and an x86-64 GCC return affected by per-function target options.
- The ABI Forge matrix exercises native GCC target options and C-facing Rust
  cdylibs. Its frozen C client uses the cbindgen output of the producer source.

- Report a deployment risk when a retained ELF dependency resolves in the
  complete baseline graph and is missing from the candidate search.
- Preserve native GCC decimal floating-point formats and distinguish equal-size
  binary replacements. Recognize equivalent C record typedef spellings for
  fields while preserving ABI changes to atomic aggregates.
- ABI Forge verifies the native glibc profile and covers late-loaded TLS,
  nested wide-vector aggregates and an explicit Microsoft calling convention
  on Linux. CI publishes a digest index with the per-family witness receipts.

- SysV wide-vector checks follow mixed integer and SSE register rollback,
  hidden result pointers and stack-passed x87 arguments. Compiler witnesses
  cover 32-byte and 64-byte vector alignment in variadic overflow and the
  default promotions of fixed-underlying-type enums.
- Capture dynamic TLS descriptor and exported TLS symbol changes with
  glibc thread and loader witnesses. Check retained weak unversioned imports
  when the client starts using its fallback.
- Resolve C23 expression-derived fixed array pointers in return types and
  observe plain char signedness in nested callback results. Recover recorded
  decimal type encodings in legacy native GCC snapshots.

- On glibc Linux x86-64, report changed providers for retained GNU-versioned
  symbols and an optional versioned import that takes a different fallback.
  Validate the named dependency's mandatory version node independently.
- Preserve Clang's per-function native vector result features, including
  distinctions between direct results and hidden aggregate result storage.
  Track real and complex floating-point arguments in the SysV vector bank.
- Check the generated Fortran C descriptor boundary against native compiler
  lowering. Index CI's live and stored comparison reports and verify their
  evidence and results against the independent generator witnesses.
- Preserve VLA element types and compare promoted anonymous fields across
  checkouts. Observe C union argument transport, nested extended floating
  formats, Clang register conventions and the effective native GCC calling ABI.
- Witness exported TLS alignment and default ELF version changes with frozen
  clients. Check half-precision and bit-precise integer register boundaries
  and native bit-field allocation under explicit compiler profiles.

- Native Linux x86-64 L2 compares ELF data and thread-local storage aliases,
  including weak and GNU-versioned exports. Changing an indirect function
  into a data export now reports a symbol type break.
- Replay shared dependency names and weak interposition with glibc. Frozen
  clients exercise the Rust and Fortran aggregate boundaries, narrow
  integer widths, variadic promotions, mixed register classes, signed
  bit-field allocation, and atomic scalar and aggregate layout.
- Equivalent C VLA expressions and fixed complex array element typedefs
  compare clean where the compiler and target facts establish equivalence.
