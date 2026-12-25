### Fixed

- **A type written through an alias is no longer a changed type.** `Num get(Num)`
  for `int get(int)` under a new `typedef int Num`, `RecP` for `Rec *`, a
  qualified for an unqualified name, a member typedef and an alias template now
  give no finding in returns, parameters, fields, variables, overload sets and
  constructors. They were reported as `func_return_changed` (breaking) or
  `abi_equivalent_type_changed` (risk). A name that could mean two types is
  still reported.
