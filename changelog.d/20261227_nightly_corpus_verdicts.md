### Fixed

- An enum that the new debug information only declares (`enum class E : int;` in
  every unit) is no longer reported as having lost every enumerator, which was
  BREAKING. `layout_unverifiable` says that its values were not compared. A
  snapshot records the difference as `abicheck.unlisted_enums`.
- `mandatory_template_param_added` needs headers on both sides. An exported
  `f<int>` that became `f<int, int>` also fits a parameter with a default, so
  debug information or symbols alone no longer claim an API break.
- On i386 Linux, a by-value parameter or callback parameter whose class stops or
  starts being trivial for calls is reported as `value_abi_trait_changed`, as on
  x86-64. An already built client passes a copy where the library now expects an
  address.
- The GCC header backend compares `va_list` parameters
  (`param_became_va_list`, `param_lost_va_list`) and the member order that C++20
  designated initializers follow (`aggregate_designator_order_changed`). Rebuild
  the plugin (`python -m abicheck.extract.headers.gcc.build`) to get both.
