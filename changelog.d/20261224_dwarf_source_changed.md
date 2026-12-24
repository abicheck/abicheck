### Changed

- **Missing debug information is disclosed, not read as a change** — units built
  with `-g1` or `-gline-tables-only`, code built without `-g`, a lost `.dwo` or
  dwz file, and records a unit only declares are named in the report with partial
  assurance. Their types are neither added nor removed. A comparison that has no
  type description on either side is `UNCONFIRMED`.
- **Two DWARF versions are compared in the terms both can express** — `_Atomic`,
  rvalue references and namespaces that only one side's version can record are no
  longer a difference.
- **Mach-O data exports are recognized by section attributes** — constants in
  `__TEXT,__const` and tables in `__DATA_CONST` are now data, not functions. Dump
  a stored Mach-O baseline again before comparing against it.
