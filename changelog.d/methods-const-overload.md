### Fixed

- **`removed_const_overload` compares members of one class.** A `const` member of
  one class and a non-`const` member with the same name in another class were
  treated as one overload pair, and a `const` member that is still declared could
  be reported as removed.
