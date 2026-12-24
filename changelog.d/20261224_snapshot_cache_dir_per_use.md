### Fixed

- A process that serves several dumps uses the snapshot cache directory of the
  current `XDG_CACHE_HOME`. It kept the one set when abicheck was imported.
