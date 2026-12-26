### Fixed

- **Both releases are read in one language** — without `compile.lang`, each
  side's headers decided the language alone, so one `noexcept` or a first
  constructor made `compare` read one release as C and the other as C++. The
  report then had a false `func_language_linkage_changed` (`BREAKING`) for plain
  declarations and false `inline_function_removed` for implicit members, and
  missed a struct that stopped being trivially copyable. `compare` now reads the
  C side again as C++ when the other side is C++ and its library exports no
  declared function under the plain C name. For a stored snapshot, which cannot
  be read again, an unproven C linkage is unknown rather than a change; dump C++
  headers with `compile.lang: c++` so that changes only C++ shows are seen. The
  first reading stays when the headers are not valid C++ or lose a declaration.
