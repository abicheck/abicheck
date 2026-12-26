### Fixed

- The Clang header backend keeps the members of an unnamed union or struct that
  carries an attribute. `#pragma GCC visibility push` gives every record one,
  so later changes to such a union went unreported.
