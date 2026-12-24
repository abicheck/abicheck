### Fixed

- **A suppression file refused by `suppression.strict` or
  `suppression.require_justification` exits `64`** — as a malformed one
  already did. An expired rule or a missing `reason` exited `1`, the code a
  severity gate also uses, so CI could not tell "fix the waiver file" from
  "the ABI changed". The error now names `--suppress`.
