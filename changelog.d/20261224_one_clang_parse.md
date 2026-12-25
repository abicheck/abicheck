### Changed

- A dump with the default CastXML frontend runs clang once for each header set instead of twice. A library whose headers include several standard library headers takes about a fifth less CPU time.

### Fixed

- A dump of a library with large headers could miss facts about template specializations that the headers only name. It happened when the header graph's own clang run finished before the declarations asked for the same result.
