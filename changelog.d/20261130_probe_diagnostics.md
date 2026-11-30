### Fixed

- Compiler probe failures retain the first GCC or Clang error diagnostic in the matrix. Probe configurations also accept `-pedantic-errors` for strict dialect checks.
- Comparing matched probe matrices now reports a source API break when an unchanged consumer compiled with the old headers and receives a source error with the new ones. A manifest can declare a `release_root` so per-release include directories remain comparable across checkouts.
- Public-header records explicitly identified by Clang as global remain in the public surface even when no exported signature names them.
