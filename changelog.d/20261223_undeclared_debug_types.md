### Fixed

- **Headers no longer hide a private type's layout change.** With `-H`, a
  struct, union or enum that only the debug info describes was dropped before
  any finding existed: `--contract all` exited `0` with `NO_CHANGE` for a pair
  that exits `4` without headers. Such changes are now recorded with
  `surface_facts.declared_in_headers: "false"`. `--contract all` gates on
  them. The default contract keeps its verdict and lists them in the
  out-of-surface ledger as `non-public-type`. `--contract exports` excludes
  them when every export is declared, and otherwise leaves them unresolved.
  Snapshots dumped with headers now keep the library's own undeclared debug
  types; re-dump a stored baseline to compare them.
