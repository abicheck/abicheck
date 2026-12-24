### Fixed

- **`project capture-baselines` and the client matrix work when abicheck is
  installed in the per-user site directory.** Each client's `dump` or `compare`
  runs in an isolated child interpreter, which ignored `pip install --user`
  packages and stopped with `No module named abicheck`.
