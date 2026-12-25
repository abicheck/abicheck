### Added

- **Nested type access** — `TYPE_ACCESS_CHANGED` (API break) and `TYPE_ACCESS_WIDENED` (compatible) report a nested class, enumeration, typedef or template whose access changed.
- `USING_DECLARATION_REMOVED` also reports a namespace that is no longer `inline` and a C-linkage function or variable that left its namespace. Both keep their symbols and lose the old scoped name.

### Fixed

- **Moves that keep the old name** — a header-only type, enumeration, function, constant or template that moved to another namespace, or was renamed, is graded compatible when a using-declaration, using-directive, alias or inline namespace still reaches an equivalent definition from the old name. An inline method pulled up to a public base is compatible as well. An exported entity, a different definition, an unreachable name or a function that an unqualified call no longer finds through its argument still gates.
- **Whole contract of a moved declaration** — a kept name counts only when nothing behind it changed: special members, aggregate initialization, `final`, nested types and enumerators, member typedefs, constants, hidden friends, virtual function order, template heads, defaults, constraints and specializations. Any other move is an API break. A class moved with its hidden friends, a template with its specializations a concept with one definition, and an alias template with a renamed parameter compare compatible.
- **Unnamed enumerations and global types that moved** — `enum { VER };` or `struct S` moved into a namespace or class is reported as removed unless a using-declaration or using-directive keeps the old name.
- **Types of a replaced version** — a function, variable or field that uses `a::v1::S` before and `a::v2::S` after is reported on CastXML as well, also for enumerations, incomplete classes and templates. `USING_DECLARATION_REMOVED` reports types that can no longer be named through the inline namespace that is gone. A type that moved into an inline namespace of any name is compared with its old definition, with headers or debug information.
- **Versioned namespaces** — `INLINE_NAMESPACE_VERSION_BUMPED` is reported only for a version that is gone. A library that keeps `v1` beside a new inline `v2` compares compatible.
- **Private members** — changes to a private nested type, typedef, unexported method, method template or static member, `explicit` added to a private constructor and `mutable` dropped from a private member, are placed outside the public surface when no public declaration, inline body, friend or by-value member of the old headers refers to it.
- **Literal operators on CastXML** — `operator""_x` declarations, which CastXML leaves out, are read from the clang pass, so their removal and signature changes are reported.
