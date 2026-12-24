### Added

- **DWARF is read from every place a build leaves it** — split DWARF (`.dwo`
  files and `.dwp` packages), type units, dwz supplementary files, Zstandard
  sections, the file named by `.gnu_debuglink`, DWARF inside a MinGW DLL, and
  Mach-O dSYM bundles now describe declarations and layouts as inline DWARF
  does. `--debug-info` also takes a `.dwp` or `.dwo` file or a dSYM bundle.
- **A slot retyped between two types of the same bare name is reported** —
  `one::T *` to `two::T *` is `func_params_changed`, `func_return_changed`,
  `var_type_changed` or a field type change, from DWARF and from headers.
- **DWARF catalog in abiforge** — `python -m abiforge.run.dwarf_catalog OUT`
  checks about 200 C and C++ constructs under every installed compiler and 58
  debug encodings, judged from DWARF alone.
