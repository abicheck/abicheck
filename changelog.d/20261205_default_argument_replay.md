### Fixed

- **Source replay no longer escalates a default-argument edit to an API break.**
  With `--sources`, a changed default argument was reported as
  `default_argument_changed` (API_BREAK). Without sources, the same edit read
  `param_default_value_changed` (COMPATIBLE), and an added default was flagged
  at all. Replay now follows the header tier: an added default is not a change,
  a changed value is `default_argument_changed` (COMPATIBLE, the same event as
  `param_default_value_changed`), and a removed default is
  `param_default_value_removed` (API_BREAK). See ADR-030's 2026-12-05 amendment.
  A default whose value contains a comma (a string literal, a call) or whose
  parameter is unnamed is read whole, and the replay copy is paired with the
  header finding of the same overload, not merely the same function name.
- **An inline body no longer reads as changed when only a lambda moved.**
  The `--sources` body fingerprint hashed each lambda and unnamed type with its
  source line, so an edit elsewhere in the file reported `inline_body_changed`
  on untouched inline functions. Closures are now numbered by order.
- **Gaining a source-to-binary mapping is not a mapping change.**
  `source_to_binary_mapping_changed` fired when a declaration gained its first
  exported symbol, which the binary tier already reports as an addition.
- **A GCC `-mveclibabi=` build no longer fails the header and source parse.**
  The flag was forwarded from the compile database and from `DW_AT_producer`
  into castxml and clang, which reject it. It is still recorded and compared
  as build evidence; it is no longer replayed into a parse.
- **Adding an explicit template instantiation is not a template body change.**
  clang nests instantiations and specializations inside a template's AST node,
  and they were hashed into its body fingerprint, so `template long f<long>(long);`
  reported `template_body_changed`. The fingerprint now covers the pattern only.
- **A template's body fingerprint no longer depends on its instantiations on
  MSVC targets.** clang delays parsing a template body there until something
  instantiates it, so adding an instantiation filled in an empty body. The
  source-file AST pass now runs with `-fno-delayed-template-parsing`; header
  dumps keep MSVC's delayed parsing, which MSVC-only headers rely on.
- **A replay default-argument finding folds into its header copy on a MinGW
  binary analysed in MSVC mode.** The replay names the function by an MSVC
  decoration that the demangler does not read, so it had no overload to pair
  on. It now pairs on the qualified name, but only when the header tier
  reported a single overload of that name.
