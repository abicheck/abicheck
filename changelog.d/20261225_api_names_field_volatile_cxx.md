### Fixed

- **A member that became `volatile` is a source break in C++** — `int *p =
  &s.f` and `int &r = s.f` do not compile once `f` is `volatile`. The finding
  stays a risk in C, where the conversion only needs a diagnostic.
