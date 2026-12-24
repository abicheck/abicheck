### Fixed

- **A corrupt, truncated or too-new operand exits `64` on every command** — a
  damaged snapshot, stored bundle-facts document or binary given to `compare`,
  `dump` or `deps` exited `1`, the code of an analysis that failed or a
  severity gate, although the documentation reserves `64` for unreadable
  input. A header parse error or a missing toolchain on a usable input is
  still `1`. The typed API raises the new `UnusableInputError`, a
  `SnapshotError`, for these cases.
