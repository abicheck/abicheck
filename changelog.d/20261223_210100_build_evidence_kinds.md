### Added

- **A CMake build directory now supplies its targets, not only its compile commands.**
  `--build-info <dir>` also reads the CMake File API reply in that directory, and the
  configure step abicheck runs for `--sources` asks for one. Comparisons can now report
  `include_graph_public_header_drift`, `generated_header_reaches_public_api`,
  `build_option_reaches_public_symbol` and `target_dependency_added` for CMake projects.
- **A Ninja build that reads a generated file without depending on it is reported** as
  `generated_file_dependency_unstable`, naming the object and the file.
- **A changed optimization level, code generation option, CMake version or generator is
  reported** as `build_context_changed`, which is compatible.

### Fixed

- **A baseline whose build data names no targets no longer counts as proof that it had none.**
  Comparing it with a build that names targets could report every dependency and generated
  header as new.
