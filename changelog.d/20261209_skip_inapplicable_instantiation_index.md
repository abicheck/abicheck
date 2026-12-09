### Fixed

- Skip template-instantiation replacement indexing when a comparison has no
  applicable public export removal or surviving public export. This avoids
  scanning large binary-only symbol tables for findings that require public
  declaration evidence.
