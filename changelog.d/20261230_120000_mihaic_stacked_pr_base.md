### Fixed

- **Find the base of stacked pull requests** in `fetch-base-artifact`,
  `fetch-main-snapshot` and the main Action's `delta-baseline: main`. They
  took the temporary merge commit of the pull request below as the base and
  reported `base_not_snapshotted`. They now use the commit of the stack's
  target branch that the whole stack is merged onto, so the comparison covers
  the pull request and those below it.
