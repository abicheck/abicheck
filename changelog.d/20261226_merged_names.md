### Fixed

- A class, function or namespace version that moved while its old name still
  reaches the same declaration is graded as compatible again when its bases or
  virtual table are compared too, and a name that finds an identical version in
  another inline namespace is no longer reported. A moved class whose vtable
  slots stayed is not a vtable change, and with CastXML a moved class that lost
  an implicit member is a source break again.
