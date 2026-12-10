### Fixed

- Preserve Clang partial specializations with concrete template arguments through
  a compiler text AST when JSON leaves those arguments empty. Qualified template
  identities distinguish specializations that use templates with the same name.
