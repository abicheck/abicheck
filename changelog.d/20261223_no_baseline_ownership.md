### Fixed

- `compare --no-baseline` on a library file now applies the `scope:` ownership
  keys (`dependencies`, `private_headers`, `private_namespaces`,
  `dependency_evidence`) and `scope.public_header_dirs`, as `dump` and the
  two-sided `compare` do. The audit resolved the project config and then ignored
  them, so a vendored dependency's headers were reported as this library's
  missing exports (`public_not_exported`).
