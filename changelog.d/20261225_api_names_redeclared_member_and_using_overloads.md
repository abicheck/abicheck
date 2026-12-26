### Fixed

- **Overload sets that a derived class changes** — a derived class that
  redeclares a base member with the same parameters reads as
  `base_member_hidden` (a risk: a rebuilt call selects the new function; an
  override of a virtual function stays quiet, a non-public redeclaration is a
  source break). A using-declaration that adds base overloads to a name the
  class already declares reads as `overload_added`.
