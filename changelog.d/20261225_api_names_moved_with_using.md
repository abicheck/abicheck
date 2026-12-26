### Fixed

- **A type that moved and left its name behind is not a removal** — a class,
  enumeration or inline function that moved to another namespace, with a
  using-declaration or alias under the old name, is compared with its new
  self. Its layout and its exported symbols are still compared, and a changed
  layout or a missing symbol is still a break.
