### Fixed

- A changed version script, export map or SONAME no longer raises a compatible
  comparison to `COMPATIBLE_WITH_RISK` when both libraries' export tables were
  read and the build data says which target the library is. The
  `link_export_policy_changed` finding stays in the report with the rule
  `export-policy-result-compared`; any export the new policy moved has its own
  finding and verdict.
- Build evidence given to `compare` with `--build-info` or `--sources` is now
  matched to the library being compared, as `dump` already does. Options and
  link steps of other targets in the same build are no longer read as the
  library's.
- Functions in a library built by GCC with `-flto` keep their parameters and
  their `...`. An instance with no parameters of its own is read together with
  the declaration it points to.
- `--ast-frontend gcc` records whether a function returns a struct by value, so
  `struct_return_convention_changed` is reported there as with CastXML and
  Clang.
- Packed C bit-field structs in a library built by Clang take their layout from
  the debug information when the headers were read by the GCC backend, which
  lays them out differently.
- A class whose virtual functions keep their slots is no longer reported as
  `type_vtable_changed` when they are only declared in another order, for
  example when an inherited virtual destructor becomes an explicit one. Bases
  in other namespaces are now followed by identity.
- CastXML reads headers that include `<functional>`, or `<ranges>` in C++20,
  from GCC 16's standard library below C++23. They failed with "explicit object
  parameters are incompatible with C++ standards before C++2b".
