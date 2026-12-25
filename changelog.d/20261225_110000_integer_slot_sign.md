### Fixed

- **A sign change of an 8- or 16-byte integer is a break again** — a
  parameter, return, field or variable that goes from `long` to
  `unsigned long`, or between `__int128` and `unsigned __int128`, now keeps its
  type change (`BREAKING`, exit 4). It was reported as
  `abi_equivalent_type_changed` (exit 0), although an existing client that
  stores -1 is read as `2**64 - 1`, as with any smaller integer. Retypes that
  keep the sign, such as `long` to `long long` on LP64, stay compatible.
