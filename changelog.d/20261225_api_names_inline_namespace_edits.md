### Fixed

- **Inline namespaces are read from the headers** — one function moved into,
  out of or between inline namespaces is enough for `inline_namespace_moved`
  where the headers say which namespaces are inline; without headers two
  versioned symbols still have to agree. A namespace that stops being inline
  reads as `using_declaration_removed` when callers lose the shorter name.
  Adding a new version beside the old one is no longer a version bump.
