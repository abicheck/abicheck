### Changed

- A CastXML header scan no longer builds the toolchain-header functions that
  dependency scoping then drops. One Intel SVS `dump` with headers takes about
  24% less time (398 s to 304 s), and a oneDAL comparison about 23%. `dump --include-system-declarations` still
  records them all.
- When CastXML finds templates it must complete, the header graph's clang run
  is restarted with them at once. Before, it ran to its end and its result was
  dropped unread.
- A full temporary disk is reported when it stops the clang AST from being
  compacted, a fallback that needs several times the memory.

### Fixed

- `public_reachability_changed` no longer reports standard-library and other
  toolchain functions as entering or leaving the library's public headers.
