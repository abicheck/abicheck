### Fixed

- Public macros are compared when `-H` names several headers or a directory, and
  when one release includes another system header (`#include <stdint.h>`). Before,
  no macro was compared in either case. A macro that differs only because the two
  systems define theirs differently is named in a note and is no finding.
- A changed constructor or destructor of a private class template that a public
  inline body runs is reported.
- `FOO_VERSION_MAJOR` and `FOO_VERSION_MINOR` of `libfoo` are read as its release
  number without a third number.
