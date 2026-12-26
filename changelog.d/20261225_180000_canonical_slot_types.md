### Fixed

- **A C++ type that is only written in another way is no longer a break** — a
  result, field, base class, variable or alias respelled through a scoped
  typedef or alias template (`handle` for `void *`), or with its default
  template arguments written (`sycl::buffer<float, 1>` for
  `sycl::buffer<float>`), gated at exit 4. Snapshots now record the canonical
  type of each such slot, and the change is dropped when both sides name the
  same type. CastXML constructor parameters, which read as a removed and an
  added overload, are covered too. A baseline without the new rows is compared
  as before. A typedef with an attribute, such as `aligned`, still counts as
  another type.
- **Record layouts from a header that failed to parse are not used** — when the
  Clang layout pass stopped at a fatal error, such as a missing include, it
  recorded sizes without the members whose types it could not name. The
  snapshot now states that the layout is unavailable.
