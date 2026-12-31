---
doc_type: reference
audience:
  - ci-owner
  - library-maintainer
level: intermediate
depends_on:
  - actions/fetch-base-artifact/action.yml
  - actions/fetch-base-artifact/run.sh
  - action/stack-chain.sh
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
  merge-commit`, the default for `pull_request`), or for a
  [stacked pull request](#stacked-pull-requests) the commit the whole stack is
  merged onto; the unique merge-base with
  the base branch for a head checkout (`mode: head`); `base_sha` for a
  merge-queue entry; or the commit the caller passes as `base-sha` (push,
  `workflow_dispatch`). Never a nearby commit.
- **Provenance.** The artifact must have exactly `artifact-name`, and the run
  that uploaded it must have built the exact base commit using `workflow`
  in this repository. Eligible runs are `push`, `workflow_dispatch` or
  `schedule` on `branch`, and `merge_group` on that branch's merge queue.
  A `pull_request` run can never supply the base.

Unlike a snapshot, the artifact is accepted while its producer run is still
in progress: a build job typically uploads the package before the test jobs
start. By default a run that has *finished* must have succeeded; set
`publisher-jobs` to judge only the jobs that build and upload the package
(see [Publisher jobs](#publisher-jobs)).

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

### Stacked pull requests

In a [GitHub stack](https://docs.github.com/en/pull-requests/reference/stacked-pull-requests),
the merge commit of each pull request is built on the merge commit of the one
below it, which is on no branch and has no build of its own. The Action follows
first parents down to the first commit on the branch the stack targets, and
uses that commit as the base. The comparison therefore covers the pull request
**and those below it**. The bottom pull request is compared as usual.

`fetch-depth: 2` is still enough: the Action reads the lower commits from the
GitHub API, which needs `permissions: contents: read`. If that lookup fails,
the outcome is `lookup_failed`.

### Merge queues

If GitHub fast-forwards the target branch to the commit built by the queue,
the next PR can reuse that build without a duplicate push build. The
`merge_group` run must have a `head_branch` of
`gh-readonly-queue/<branch>/<entry>` and a `head_sha` equal to the selected
base SHA. If merging changes the SHA, build the resulting commit separately.

When the check runs inside the queue, the previous entry may still be
building. Allow enough time for its upload and set the job timeout above
that limit. For example, to wait up to an hour in the queue and ten minutes
on PRs, set this input under `with`:

```yaml
wait-timeout: ${{ github.event_name == 'merge_group' && 3600 || 600 }}
```

The Action waits while a matching run is pending. A longer timeout cannot
help if no matching run exists.

### Push and `workflow_dispatch`

A push checkout has one parent and no PR merge commit, so `mode: auto`
reports `base_unknown`. Pass the base the workflow already knows:

```yaml
- uses: actions/checkout@v6
  with:
    fetch-depth: 2
- id: base-sha
  if: github.event_name != 'pull_request'
  env:
    GH_TOKEN: ${{ github.token }}
    DEFAULT: ${{ github.event.repository.default_branch }}
    BEFORE: ${{ github.event.before }}
  run: |
    if [[ "$GITHUB_EVENT_NAME" == push ]]; then
      sha=$BEFORE                                   # the branch before the push
    elif [[ "$GITHUB_REF" == "refs/heads/$DEFAULT" ]]; then
      sha=$(git rev-parse HEAD^)                    # manual run on main
    else
      sha=$(gh api "repos/$GITHUB_REPOSITORY/branches/$DEFAULT" --jq .commit.sha)
    fi
    echo "sha=$sha" >> "$GITHUB_OUTPUT"
- id: base
  uses: abicheck/abicheck/actions/fetch-base-artifact@v1
  with:
    workflow: build.yml
    artifact-name: svs-linux-x86_64
    base-sha: ${{ steps.base-sha.outputs.sha }}     # empty on pull_request
```

`base-sha` must be a full 40- or 64-character lowercase hex SHA; a ref name,
an abbreviation or `HEAD^` fails the step with an error rather than being
resolved, so a wrong value never silently becomes the branch tip. The
all-zero `github.event.before` of a branch-creating push is `base_unknown`.
`base-sha` needs `mode: auto`; the branch check still applies (`branch`
defaults to the default branch when there is no PR).

### Publisher jobs

The Actions artifact API links an artifact to its workflow **run** only:
`workflow_run` carries the run id, `head_sha`, `head_branch` and repository
ids, but no attempt and no job. With `publisher-jobs` the Action therefore
reads each candidate run's jobs from its latest attempt
(`GET /actions/runs/{id}/jobs?filter=latest`, which also lists jobs carried
over from an earlier attempt by "re-run failed jobs") and uses the artifact
when every named job concluded `success`, whatever the run concluded:

| Named jobs (latest attempt) | Outcome |
|---|---|
| all `success` (another job failed, or still runs) | `resolved` |
| one `failure`, `cancelled` or `skipped` | `base_failed` |
| one missing from a finished run | `base_failed` |
| one queued, running, or not started while the run runs | `base_pending` (waits up to `wait-timeout`) |
| job list lookup failed | `lookup_failed` |

Repository, workflow, event, branch and head-SHA checks are unchanged, so a
same-named artifact of another commit or workflow is still
`untrusted_source`. Names are matched exactly as the jobs API reports them;
a matrix job's name includes its matrix values, e.g.
`Build and unit tests for C++ runtime bindings (with static library)`.

```yaml
    publisher-jobs: |
      Build and unit tests for C++ runtime bindings (with static library)
```

Add `publisher-step` when a job uploads the artifact before running tests.
The Action requires that exact step to conclude `success` in each named job.
A test failure later in the same job still permits the upload to be used. A
queued or running upload keeps the Action waiting. A failed or skipped upload,
or one missing from a finished job or run, produces `base_failed`. The same
run-level provenance checks apply because the artifact API identifies only
the workflow run.

```yaml
    publisher-jobs: Build and unit tests for C API (with static library)
    publisher-step: Upload C API bindings artifacts
```

## Inputs

| Input | Default | Meaning |
|---|---|---|
| `workflow` | required | Producer workflow file name or path. |
| `artifact-name` | required | Exact artifact name; no wildcards. |
| `destination` | `$RUNNER_TEMP/abicheck-base-artifact` | The artifact is unpacked into a new subdirectory here. |
| `wait-timeout` | `1800` | Seconds to wait while the producer run is queued or running without the artifact (`base_pending`). |
| `mode` | `auto` | `merge-commit`, `head`, or `merge-group` (`auto` picks `merge-group` on `merge_group` events). |
| `base-sha` | empty | Exact base commit for push / `workflow_dispatch`; full SHA only. |
| `publisher-jobs` | empty | Newline-separated producer job names whose success makes the artifact usable instead of the run's conclusion. |
| `publisher-step` | empty | Exact name of the upload step that must succeed in each named `publisher-jobs` job. Requires `publisher-jobs`. |
| `branch` | PR base branch | Branch the producer must have run on. |
| `github-token` | `github.token` | Needs `actions: read`. |

## Outputs

`outcome`, `base-sha`, `run-id`, `artifact-path`, `message`. `artifact-path`
is set only when `outcome` is `resolved`. For an unavailable base,
`message` explains the outcome; when the resolver found a trusted producer
run but no usable artifact (for example `base_pending` or `base_failed`), it
also links that run. `run-id` is set only for `resolved`
and `download_failed` (whose `message` names the run number without a link).

| `outcome` | Meaning |
|---|---|
| `resolved` | The artifact was downloaded and unpacked. |
| `base_unknown` / `base_ambiguous` | No exact base could be chosen from the checkout (shallow history, not a merge commit and no `base-sha`, several merge-bases, all-zero `base-sha`, a stack that does not reach its target branch). |
| `base_pending` | The producer run for the base has not uploaded the artifact yet and `wait-timeout` ran out: still waiting for publication. |
| `base_failed` | The producer run failed, or a required publisher job or step failed or is missing. |
| `base_not_snapshotted` | The producer workflow never ran for the base. |
| `snapshot_missing` | The producer run succeeded but lists no such artifact (expired, deleted, or never uploaded). |
| `base_expired` | The artifact exists but has expired. |
| `untrusted_source` | A same-named artifact exists but fails a provenance check. |
| `lookup_failed` | The GitHub API lookup failed. |
| `download_failed` | The trusted artifact was found, but downloading or unpacking it failed. |

A non-`resolved` outcome is a normal result: the step succeeds, and the
workflow decides whether a missing base fails the check.
