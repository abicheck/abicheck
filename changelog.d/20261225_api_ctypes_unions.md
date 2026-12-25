### Fixed

- A union alternative that keeps its type under a new name is reported as
  `field_renamed` (a source break). It was reported as one alternative removed
  and one added, a binary break. This also holds for a union declared inside a
  struct.

### Added

- `union_first_member_changed` (a risk): the first alternative of a union gave
  way to one of another type, so `{value}` without a designator now writes a
  different member. It covers named, embedded and anonymous unions.
