---
doc_type: reference
audience:
  - ci-owner
  - library-maintainer
level: intermediate
depends_on:
  - actions/fetch-base-artifact/action.yml
  - actions/fetch-base-artifact/run.sh
  - abicheck/frontends/action/base_artifact.py
  - abicheck/frontends/action/cli_base_artifact.py
  - abicheck/frontends/action/main_snapshot.py
lifecycle: active
generated: false
---

# `fetch-base-artifact` Action Reference

Downloads the ordinary CI artifact — for example a release tarball — that
the base branch's own build uploaded for the **exact** commit a pull request
is measured against. Use it when the default-branch build already publishes
the package you want to compare against, so no separate
[`main-snapshot`](main-snapshot.md) job is needed. Pass the unpacked
package to an ordinary `compare` as the old side.

It reuses `fetch-main-snapshot`'s two decisions unchanged:

- **Base commit.** The first parent of the PR merge commit (`mode:
  merge-commit`, the default for `pull_request`); the unique merge-base with
  the base branch for a head checkout (`mode: head`); `base_sha` for a
  merge-queue entry. Never a nearby commit.
- **Provenance.** The artifact must have exactly `artifact-name`, and the run
  that uploaded it must be a run of `workflow` in this repository, triggered
  by `push`, `workflow_dispatch` or `schedule` (never `pull_request`), on
  `branch`, for the base commit. A same-named artifact of any other run is
  rejected and listed in the log.

Unlike a snapshot, the artifact is accepted while its producer run is still
in progress: a build job typically uploads the package before the test jobs
start. A run that has *finished* must have succeeded.

```yaml
- uses: actions/checkout@v6
  with:
    fetch-depth: 2          # the merge commit and its first parent
- id: base
  uses: abicheck/abicheck/actions/fetch-base-artifact@v1
  with:
    workflow: build.yml
    artifact-name: svs-linux-x86_64
    wait-timeout: 1800
- if: steps.base.outputs.outcome != 'resolved'
  run: echo "::error::${{ steps.base.outputs.message }}" && exit 1
- run: abicheck compare "${{ steps.base.outputs.artifact-path }}"/svs-*.tar.gz build/svs-*.tar.gz
```

The job needs `permissions: actions: read`.

## Inputs

| Input | Default | Meaning |
|---|---|---|
| `workflow` | required | Producer workflow file name or path. |
| `artifact-name` | required | Exact artifact name; no wildcards. |
| `destination` | `$RUNNER_TEMP/abicheck-base-artifact` | The artifact is unpacked into a new subdirectory here. |
| `wait-timeout` | `1800` | Seconds to wait while the producer run is queued or running without the artifact (`base_pending`). |
| `mode` | `auto` | `merge-commit`, `head`, or `merge-group` (`auto` picks `merge-group` on `merge_group` events). |
| `branch` | PR base branch | Branch the producer must have run on. |
| `github-token` | `github.token` | Needs `actions: read`. |

## Outputs

`outcome`, `base-sha`, `run-id`, `artifact-path`, `message`. `artifact-path`
is set only when `outcome` is `resolved`; `message` always states the
outcome, or why the base is unavailable.

| `outcome` | Meaning |
|---|---|
| `resolved` | The artifact was downloaded and unpacked. |
| `base_unknown` / `base_ambiguous` | No exact base could be chosen from the checkout (shallow history, not a merge commit, several merge-bases). |
| `base_pending` | The producer run for the base has not uploaded the artifact yet and `wait-timeout` ran out: still waiting for publication. |
| `base_failed` | The producer run finished without success and no usable artifact. |
| `base_not_snapshotted` | The producer workflow never ran for the base. |
| `snapshot_missing` | The producer run succeeded but lists no such artifact (expired, deleted, or never uploaded). |
| `base_expired` | The artifact exists but has expired. |
| `untrusted_source` | A same-named artifact exists but fails a provenance check. |
| `lookup_failed` | The GitHub API lookup failed. |
| `download_failed` | The trusted artifact was found, but downloading or unpacking it failed. |

A non-`resolved` outcome is a normal result: the step succeeds, and the
workflow decides whether a missing base fails the check.
