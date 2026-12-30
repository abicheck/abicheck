### Performance

- C++ header sets with a self-nesting template are dumped with a few compiler runs
  instead of a dozen. `future<T>::then()` returns `future<future<T>>`, and abicheck
  followed that chain to an arbitrary depth. It now stops after the second level
  unless a header writes a deeper one.
- Clang is asked once for the class templates CastXML already completed, instead of
  finding them again one round at a time, and CastXML preprocesses the headers once.
- Finding `inline` definitions outside a class and naming special members of class
  templates take a fraction of the time on large headers.

### Changed

- A snapshot no longer lists classes three or more levels into such a chain. A
  baseline an earlier release wrote still does; from the next release on, comparing
  with it reports them as extractor drift instead of removals.
