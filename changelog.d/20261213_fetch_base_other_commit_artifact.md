### Fixed

- `fetch-base-artifact` and `fetch-main-snapshot` no longer report `untrusted_source` when the only same-named artifact was built from a different commit (its `workflow_run.head_sha` differs from the base). Such an artifact is listed as `other-commit` and the outcome falls through to `base_not_snapshotted` (no run for the base) or `snapshot_missing` (a trusted run for the base published, but its artifact is not listed). An artifact naming the base SHA, or no SHA, from an unconfirmed run is still refused as `untrusted_source`.
