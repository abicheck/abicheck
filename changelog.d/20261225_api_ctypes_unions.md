### Fixed

- A union alternative that provably keeps its type under a new name is reported as
  `field_renamed` (a source break). It was reported as one alternative removed
  and one added, a binary break. This also holds for a union declared inside a
  struct. Equal spellings are no proof: `a::T` and `b::T`, a typedef with a new
  target and an unnamed struct with other members stay a removal and an addition.
- `field_renamed` of a struct member needs the same proof. A member that became a type of
  the same bare name from another namespace was reported as a source break.

### Added

- `union_first_member_changed` (a risk): the first alternative of a union gave
  way to one of another type, so `{value}` without a designator now writes a
  different member. It covers named, embedded and anonymous unions.
