### Fixed

- **A gained default member initializer is reported** — giving a member an
  initializer reads as `field_default_initializer_changed`. A caller's `T
  t{};` holds zero there before a rebuild and the initializer after it; only a
  changed or removed initializer was reported.
