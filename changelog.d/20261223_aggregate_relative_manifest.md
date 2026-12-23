### Fixed

- **`actions/aggregate` works with its default `manifest-path`.** A relative
  path was resolved inside `reports-dir`, so every run that did not pass an
  absolute path ended in a usage error.
