### Fixed

- `sources.exclude` in `.abicheck.yml` now keeps the matching source files out of
  build and source evidence. It was accepted and ignored. The report counts and
  names what was excluded. If only the new side was collected under a rule,
  source-level removals are withheld for that pair and
  `source_fact_coverage_incomplete` says so, so excluding a file cannot look like
  removing its API.
- `sources.public_headers` in `.abicheck.yml` now defines which headers are public
  for source collection, in addition to `-H`. It was accepted and ignored, so
  `dump --sources` without `-H` recorded an empty source surface.
