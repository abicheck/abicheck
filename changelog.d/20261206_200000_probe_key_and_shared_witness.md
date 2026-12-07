### Performance

- A castxml probe parse (the unparseable-header search) no longer builds
  a cache key, which hashed every include root once per probe.
- A cache-producing parse's before-parse dependency witness is shared within
  one request. The after-parse check still walks the tree fresh, so an
  edit made after the shared witness stores nothing, as before.
