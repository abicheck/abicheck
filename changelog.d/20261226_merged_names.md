### Fixed

- A class, function or namespace version that moved while its old name still
  reaches the same declaration is graded as compatible again when its bases or
  virtual table are compared too, and a name that finds an identical version in
  another inline namespace is no longer reported.
