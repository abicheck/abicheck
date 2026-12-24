### Fixed

- The snapshot cache follows a change of `XDG_CACHE_HOME`, `HOME` or `ABICHECK_TEMPORARY_SNAPSHOT_DIR` made after `abicheck` was imported.
- A snapshot cache directory of any name inside an include root is no longer read as a header input, so repeated runs hit the cache.
