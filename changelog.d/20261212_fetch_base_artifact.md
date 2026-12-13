### Added

- `actions/fetch-base-artifact`: download the ordinary CI artifact (for example a release tarball) that the base branch's build uploaded for the exact commit a pull request is measured against. It reuses `fetch-main-snapshot`'s base-commit rule and provenance checks (repository, workflow, branch, push-type event, commit), accepts an artifact its producer already uploaded while that run's tests still run, and reports `outcome`, `base-sha`, `run-id`, `artifact-path` and `message`, naming waiting-for-publication, missing artifact and download failure separately.
