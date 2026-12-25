### Added

- **Nested type access** — `TYPE_ACCESS_CHANGED` (API break) and `TYPE_ACCESS_WIDENED` (compatible) report a nested class, enumeration, typedef or template whose access changed.
- `USING_DECLARATION_REMOVED` also reports a namespace that is no longer `inline` and a C-linkage function or variable that left its namespace. Both keep their symbols and lose the old scoped name.

### Fixed

- **Moves that keep the old name** — a header-only type, enumeration, function, constant or template that moved to another namespace, or was renamed, is graded compatible when a using-declaration, using-directive, alias or inline namespace still reaches an equivalent definition from the old name. An inline method pulled up to a public base is compatible as well. An exported entity, a different definition, an unreachable name or a function that an unqualified call no longer finds through its argument still gates.
- **Versioned namespaces** — `INLINE_NAMESPACE_VERSION_BUMPED` is reported only for a version that is gone. A library that keeps `v1` beside a new inline `v2` compares compatible.
- **Private members** — changes to a private nested type, typedef, unexported method, method template or static member, `explicit` added to a private constructor and `mutable` dropped from a private member, are placed outside the public surface when no public declaration, inline body, friend or by-value member of the old headers refers to it.
- **Literal operators on CastXML** — `operator""_x` declarations, which CastXML leaves out, are read from the clang pass, so their removal and signature changes are reported.
