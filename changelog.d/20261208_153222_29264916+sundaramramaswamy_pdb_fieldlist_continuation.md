### Fixed

- **PDB field-list continuations:** Decode the CodeView `LF_INDEX` tag so
  continued enum and struct members are included in ABI analysis. Long
  continuation chains are read in order, and cyclic links fail parsing.
