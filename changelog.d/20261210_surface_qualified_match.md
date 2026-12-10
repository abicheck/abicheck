### Changed

- ADR-096 surface coverage now matches a finding to a surface difference by
  scope: a qualified finding name explains only an entity in that scope, a
  member composes with its record, and template arguments stay part of the
  name. Only an unqualified finding still matches by leaf name.
