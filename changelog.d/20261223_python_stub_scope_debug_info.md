### Fixed

- **A `.pyi` stub scopes out native churn of a `-g` extension module too** —
  debug info was taken for a public C-header surface, so removing an internal
  helper or resizing an internal struct reported `BREAKING` with `-g` and was
  demoted to `off-python-surface` without it. Only real public headers now
  outrank the stub. Findings that only debug info shows (a changed pointer
  level, a type that became opaque, a resized variable) are placed the same
  way. Python-visible, loader-visible and header-declared breaks still gate,
  and a run whose supplied headers could not be read keeps every native
  finding.
