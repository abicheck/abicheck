### Fixed

- **Cross-library findings reach release JUnit and SARIF** — a directory or
  package `compare` whose only break is cross-library (`bundle_soname_skew`,
  `bundle_library_removed`, ...) exited 4 while its JUnit file said
  `failures="0"` and its SARIF log named no result. Both formats now render
  every finding that belongs to no single library (cross-library, build-matrix
  and release public-surface ones), JUnit as a testsuite of its own and SARIF
  as a run whose `releaseMember` is `<bundle>` or `<release public surface>`,
  with the severity the exit code used. `review` lists these findings too, and
  HTML gained the build-matrix and release public-surface ones. A stored
  `BundleFacts` comparison's JUnit is fixed the same way.
