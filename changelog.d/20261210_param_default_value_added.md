### Added

- New `ChangeKind` `param_default_value_added` (COMPATIBLE): a parameter
  that gained a default argument is now reported, next to the existing
  `param_default_value_removed` and `param_default_value_changed`. Before,
  an added default was not a change at all, so this API evolution never
  appeared in a report.
  This includes header-only overloads with no linker name, whose old side
  had no default and so were never paired before. A call that omits the
  new argument can become ambiguous with another overload; the finding's
  impact text says so.
