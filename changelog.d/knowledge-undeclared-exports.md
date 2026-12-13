### Added

- **Probable cause: removed exports that no public header declares** — when
  `compare` has the public headers, removed exports the headers never
  declared (internal namespaces, dispatch kernels, a vendored static
  library's symbols; class vtables, typeinfo and constructors excluded) are grouped as one cause with consumer outcome `none`:
  abiforge witnessed on gcc 10–14 and clang 14–19 that a consumer built from
  the headers keeps loading after such exports are hidden. Knowledge causes
  are now attributed only when the run has the evidence their rule needs
  (ADR-098).
