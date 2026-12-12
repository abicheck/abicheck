### Added

- `.abicheck.yml` accepts `contract: {unresolved: warn}`, the same setting a
  `kind: contract` pack assigns, without a separate pack file. Because it
  relaxes the contract-coverage gate, it applies only from a config named
  with `--config`; a discovered `.abicheck.yml` is noted on stderr and not
  applied.
- Header-root inference adds versioned vendored include roots
  (`include/eve-2023.2.15/` holding `eve/...`) beside an inferred `include/`
  root, so they no longer need an explicit `-I`.

### Fixed

- A package-shipped include root nested inside the library's own include
  root (a vendored dependency) that exists on one side only, or changes its
  version suffix, no longer makes `compare` refuse the pair as incomparable
  (exit 16). Roots from outside the package still do.
- Declarations from an inferred vendored root are classified as dependency
  context, not as the library's own private headers, so a public function
  taking a vendored type is no longer reported as `private_header_leak`.
