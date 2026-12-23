### Fixed

- **`release.libraries` is no longer ignored silently** — `compare OLD_DIR
  NEW_DIR` never applied the per-library headers and profiles this key
  declares, and did not say so. It now warns, on stderr and in the report's
  `warnings`, names the libraries, and points at the route that applies them
  (store OLD with `dump --bundle-facts-out`, then compare against that file).
