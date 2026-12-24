### Fixed

- **`actions/report` loads again.** Two input descriptions contained workflow
  expressions, which GitHub evaluates while loading an Action, so it refused
  the Action and with it the reusable `report-pr.yml` workflow.
