### Fixed

- **SYCL overload withdrawal is found from the mangled name** — a symbols-only
  or DWARF snapshot now reports `SYCL_OVERLOAD_SET_REMOVED` when every
  `sycl::queue&` overload goes and the host overloads stay: the Itanium
  mangled name proves the first parameter, and overloads group by their
  demangled callable rather than the per-overload mangled spelling.
- **Versioned-symbol scheme counts renames and removal pairs together** —
  `VERSIONED_SYMBOL_SCHEME_DETECTED` no longer drops a scheme whose pairs are
  split between `FUNC_LIKELY_RENAMED` findings and removed/added pairs (seen
  on `-m32`, where two of three `api_v1_*` -> `api_v2_*` pairs read as renames).
- **Native GCC header backend keeps reachable system typedefs and call
  traits** — a public declaration spelling `time_t` keeps that typedef (and its
  alias chain), so `TIME64_ABI_CHANGED` fires on the GCC backend as on CastXML;
  the plugin now reports each class's trivial-for-calls trait
  (`!TREE_ADDRESSABLE`), so `VALUE_ABI_TRAIT_CHANGED` is detected for by-value
  parameters. Rebuild the plugin (`python -m abicheck.extract.headers.gcc.build`)
  to get the trait.
