### Fixed

- **A changed `.pyi` stub is no longer missed on a warm dump cache** — a
  snapshot served from the cache kept the Python API of whichever path had
  filled the entry, so two builds with a byte-identical extension module and
  different stubs compared as `NO_CHANGE`. A cache hit now reads the stub
  beside the requested module, and the SOABI/`abi3` tag of its file name,
  again.
