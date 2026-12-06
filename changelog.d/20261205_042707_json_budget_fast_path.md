### Changed

- **Faster JSON size and depth check on snapshot and bundle-facts load** —
  the pre-`json.loads` budget check no longer steps through every token in
  Python for a payload without backslashes: about 2–3x faster on 17–34 MB
  blobs (0.75 s → 0.39 s, 1.19 s → 0.42 s). Budgets, errors and the token
  that triggers them are unchanged; anything the fast path cannot decide
  exactly still takes the old scan.
