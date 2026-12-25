### Fixed

- Comparing two directories with `-H` no longer hangs when both releases are
  read with the same headers. The two sides could wait for each other's header
  parse until the run's time limit.
- An enum that debug information declares but no longer defines is reported as
  `enum_member_removed` for each lost enumerator, not as `type_removed`.
