### Fixed

- Dropping `nodiscard`, `warn_unused_result`, `format` or `sentinel` from a
  function is compatible: no caller stops compiling and none is compiled
  differently. The attribute macros of `sys/cdefs.h` are read by CastXML dumps.
