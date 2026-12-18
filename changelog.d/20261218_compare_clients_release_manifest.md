### Added

- **`compare-clients` downloads a verified release baseline** — the new
  `release-manifest` input reads a `sha256sum -c` manifest with one
  `# release_tag=` line and one entry, downloads that exact asset once from
  the tagged release of the current repository, checks its SHA-256 before
  any comparison and writes it to the matrix's shared baseline path. The new
  `actions/release-manifest` action returns the tag earlier (for a compiler
  checkout) with the same parser, so consumers no longer script `sed`, `awk`,
  `gh release download`, `sha256sum` and `mv` themselves.
