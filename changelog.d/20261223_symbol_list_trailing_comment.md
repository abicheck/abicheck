### Fixed

- **A `consumers.required_symbols` `@FILE` may comment an entry on its own
  line** — `plugin_run  # core entrypoint`, the form the documentation shows,
  was read as one long symbol name, and a plugin that still exported
  `plugin_run` was reported as missing it. A comment now starts at the
  beginning of a line or after whitespace; a `#` inside a name is kept. The
  public-symbols list file follows the same rule.
