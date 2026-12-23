### Fixed

- **`odr_type_variant` no longer fires for one class used by two translation
  units.** At `--depth source` a class with a user-declared constructor or
  destructor, or with defaulted members or member templates, hashed differently
  in the unit that defined or copied it, because clang adds implicit members,
  synthesized bodies and instantiations to the class there. The record
  fingerprint now covers only what the header says. The Clang facts plugin
  applies the same rule. Source facts collected by an earlier version are
  re-collected from cache, and stored snapshots compare as a different
  producer version.
