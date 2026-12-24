### Fixed

- The snapshot cache directory and the home directory replaced in recorded paths follow the current environment. Before, a process that changed `XDG_CACHE_HOME` or `HOME` after importing abicheck kept using the old values.
