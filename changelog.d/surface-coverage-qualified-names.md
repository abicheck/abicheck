### Fixed

- The surface-residual measurement (ADR-096) no longer lets a finding's bare
  name explain a same-named entity in another namespace when the finding also
  gives a qualified name: a change to `a::Widget` no longer hides an
  unexplained change in `b::Widget` (or its vtable, typeinfo and thunks).
