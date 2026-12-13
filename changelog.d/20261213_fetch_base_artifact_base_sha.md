### Added

- **`fetch-base-artifact` takes `base-sha` and `publisher-jobs`** — push and
  `workflow_dispatch` callers pass the exact base commit (`github.event.before`,
  `HEAD^`, the default branch's tip) instead of downloading the base build in
  their own shell; a malformed value fails the step instead of becoming the
  branch tip. `publisher-jobs` accepts the package once the named build jobs
  of the run's latest attempt succeeded, even when an unrelated test job of
  that run failed. The artifact API links an artifact to its run only, so
  repository, workflow, event, branch and head-SHA checks are unchanged and
  the default (run-level conclusion) policy stays as it was.
