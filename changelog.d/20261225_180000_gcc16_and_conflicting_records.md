### Fixed

- A struct tag with two definitions in the debug information is compared with one
  definition's alignment. The other's could be used, which reported
  `struct_packing_changed` for records that no one packs, in some link orders.
- With GCC 16's standard library, CastXML scans no longer add `__terminate` and
  two more libstdc++ functions to headers that include no standard header.
- The experimental GCC frontend works with GCC from conda-forge. GCC refused the
  plugin because the two record different install paths.
- `symbolic_binding_mode_changed` is reported for libraries that state
  `-Bsymbolic` only with the old `DT_SYMBOLIC` tag, as conda-forge's GCC does.
