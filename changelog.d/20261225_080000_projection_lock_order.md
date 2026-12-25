### Fixed

- **A release compare no longer hangs when two of its processes share headers.**
  One process held the lock on a stored header graph while it waited for the
  clang AST. The other held the AST's lock and waited for the header graph.
