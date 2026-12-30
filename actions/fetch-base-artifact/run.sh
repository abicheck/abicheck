#!/usr/bin/env bash
# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# The git + GitHub API half of actions/fetch-base-artifact. Every DECISION is
# in abicheck.frontends.action (select-base, resolve-base-artifact); this
# script only gathers facts and keeps "the call failed" (lookup_failed,
# download_failed) apart from "nothing is there". A non-resolved outcome is a
# normal result: the step succeeds and reports it.
set -euo pipefail

_fail() { echo "::error::$*"; exit 1; }
CLI=(python -m abicheck.frontends.action.cli)
# shellcheck source=action/stack-chain.sh
source "$(dirname "${BASH_SOURCE[0]}")/../../action/stack-chain.sh"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
BRANCH="${INPUT_BRANCH:-main}"
WORKFLOW="$(basename "${INPUT_WORKFLOW:?workflow is required}")"
NAME="${INPUT_ARTIFACT_NAME:?artifact-name is required}"
POLL="${ABICHECK_POLL_SECONDS:-30}"
PUBLISHER=()  # one --publisher-job per non-empty line of publisher-jobs
while IFS= read -r job; do
  job="${job#"${job%%[![:space:]]*}"}"; job="${job%"${job##*[![:space:]]}"}"
  [[ -z "$job" ]] || PUBLISHER+=(--publisher-job "$job")
done <<< "${INPUT_PUBLISHER_JOBS:-}"
PUBLISHER_STEP=()
if [[ -n "${INPUT_PUBLISHER_STEP:-}" ]]; then
  [[ ${#PUBLISHER[@]} -gt 0 ]] || _fail "publisher-step requires publisher-jobs."
  PUBLISHER_STEP=(--publisher-step "$INPUT_PUBLISHER_STEP")
fi

MODE="${INPUT_MODE:-auto}"
EXPLICIT_BASE="${INPUT_BASE_SHA:-}"
if [[ -n "$EXPLICIT_BASE" ]]; then
  [[ "$MODE" == auto ]] || _fail "base-sha names the base itself; leave mode at auto (got '$MODE')."
  MODE=explicit
elif [[ "$MODE" == auto ]]; then
  if [[ "${EVENT_NAME:-}" == merge_group ]]; then MODE=merge-group; else MODE=merge-commit; fi
fi
PARENTS="" MERGE_BASES="" CHAIN=""
case "$MODE" in
  merge-commit)
    PARENTS=$(git rev-list --parents -n1 HEAD 2>/dev/null | cut -d' ' -f2- || true)
    for p in $PARENTS; do git cat-file -e "$p^{commit}" 2>/dev/null || PARENTS=""; done
    if [[ "$PARENTS" == *" "* ]] && is_stacked; then
      CHAIN=$(stack_chain "${PARENTS%% *}" "$STACK_BASE_REF" | tr '\n' ' ')
    fi
    ;;
  head)
    REF="origin/$BRANCH"
    git rev-parse -q --verify "$REF" >/dev/null \
      || git fetch -q origin "$BRANCH:refs/remotes/origin/$BRANCH" 2>/dev/null \
      || REF="$BRANCH"
    MERGE_BASES=$(git merge-base --all "$REF" HEAD 2>/dev/null | tr '\n' ' ' || true)
    ;;
  merge-group|explicit) ;;
  *) _fail "mode must be auto, merge-commit, head or merge-group (got '$MODE')." ;;
esac

_field() { grep "^$1=" "$2" | tail -n1 | cut -d= -f2- || true; }
_finish() {
  echo "::notice::abicheck base artifact: $(_field message "$GITHUB_OUTPUT")"
  exit 0
}

rc=0
explicit=()
[[ "$MODE" != explicit ]] || explicit=(--base-sha "$EXPLICIT_BASE")
"${CLI[@]}" select-base --mode "$MODE" --head-parents "$PARENTS" \
  --merge-bases "$MERGE_BASES" --merge-group-base "${MERGE_GROUP_BASE:-}" \
  --stack-chain "$CHAIN" --stack-base "${STACK_BASE_REF:-}" \
  ${explicit[@]+"${explicit[@]}"} --branch "$BRANCH" --github-output "$WORK/base.out" \
  2>"$WORK/select.err" || rc=$?
cat "$WORK/select.err" >&2
[[ "$rc" == 0 || "$rc" == 3 ]] \
  || _fail "$(grep -m1 '^Error: ' "$WORK/select.err" | cut -d' ' -f2- || true) (select-base exit $rc)"
BASE=$(_field base-sha "$WORK/base.out")
echo "base-sha=$BASE" >> "$GITHUB_OUTPUT"
if [[ "$rc" != 0 ]]; then
  outcome=$(_field outcome "$WORK/base.out")
  printf 'outcome=%s\nmessage=%s\n' "$outcome" "$("${CLI[@]}" base-artifact-message \
    --outcome "$outcome" --artifact-name "$NAME" --workflow "$WORKFLOW" --branch "$BRANCH") $(_field message "$WORK/base.out")" \
    >> "$GITHUB_OUTPUT"
  _finish
fi

_lookup() {  # $1 = endpoint, $2 = jq path, $3 = output; paginated, flattened
  if gh api -X GET "$1" "${@:4}" -f per_page=100 --paginate --jq "$2" \
       > "$WORK/pages.json" 2>"$WORK/err"; then
    "${CLI[@]}" flatten-pages "$WORK/pages.json" "$3"
  else
    cat "$WORK/err" >&2; echo '[]' > "$3"; return 1
  fi
}

deadline=$(( $(date +%s) + ${INPUT_WAIT_TIMEOUT:-0} ))
while :; do
  lookup=()
  # Runs, then jobs, then artifacts: a job read as finished uploaded before
  # the artifact list is read, so that list is never older than the jobs.
  _lookup "repos/$REPO/actions/workflows/$WORKFLOW/runs" '.workflow_runs' "$WORK/runs.json" \
    -f "head_sha=$BASE" || lookup=(--lookup-failed)
  jobs_args=()
  if [[ ${#PUBLISHER[@]} -gt 0 ]]; then
    # The artifact API links an artifact to its run only, so the publisher
    # jobs' conclusions come from each candidate run's latest attempt.
    rm -rf "$WORK/jobs"; mkdir -p "$WORK/jobs"
    for id in $(python -I -c 'import json,sys
for r in json.load(open(sys.argv[1])): print(int(r["id"]))' "$WORK/runs.json" 2>/dev/null); do
      _lookup "repos/$REPO/actions/runs/$id/jobs" '.jobs' "$WORK/jobs/$id.json" \
        -f filter=latest || lookup=(--lookup-failed)
    done
    jobs_args=(${PUBLISHER[@]+"${PUBLISHER[@]}"} --jobs-dir "$WORK/jobs")
  fi
  _lookup "repos/$REPO/actions/artifacts" '.artifacts' "$WORK/artifacts.json" \
    -f "name=$NAME" || lookup=(--lookup-failed)
  # An artifact built from the base by a run the runs list did not show yet
  # (it started after that lookup) is not judged against stale run facts:
  # poll again while the wait is open.
  if [[ ${#lookup[@]} -eq 0 && $(date +%s) -lt $deadline ]] \
     && "${CLI[@]}" unseen-producer-runs "$WORK/artifacts.json" "$WORK/runs.json" \
          --base-sha "$BASE" >/dev/null; then
    echo "an artifact for $BASE names a $WORKFLOW run not listed yet; waiting"; sleep "$POLL"; continue
  fi
  : > "$WORK/resolve.out"
  rc=0
  "${CLI[@]}" resolve-base-artifact "$WORK/artifacts.json" "$WORK/runs.json" \
    --repository "$REPO" --workflow ".github/workflows/$WORKFLOW" --branch "$BRANCH" \
    --base-sha "$BASE" --artifact-name "$NAME" ${lookup[@]+"${lookup[@]}"} \
    ${jobs_args[@]+"${jobs_args[@]}"} ${PUBLISHER_STEP[@]+"${PUBLISHER_STEP[@]}"} \
    --github-output "$WORK/resolve.out" || rc=$?
  [[ "$rc" == 0 || "$rc" == 3 ]] || _fail "resolve-base-artifact failed with exit $rc."
  OUTCOME=$(_field outcome "$WORK/resolve.out")
  [[ -n "$OUTCOME" ]] || _fail "resolve-base-artifact wrote no outcome."
  if [[ "$OUTCOME" == base_pending && $(date +%s) -lt $deadline ]]; then
    echo "$WORKFLOW for $BASE has not uploaded $NAME yet; waiting"; sleep "$POLL"; continue
  fi
  break
done
if [[ "$OUTCOME" != resolved ]]; then
  cat "$WORK/resolve.out" >> "$GITHUB_OUTPUT"
  _finish
fi

ARTIFACT_ID=$(_field artifact-id "$WORK/resolve.out")
RUN_ID=$(_field run-id "$WORK/resolve.out")
_download_failed() {
  echo "::warning::$1"
  printf 'outcome=download_failed\nrun-id=%s\nmessage=%s\n' "$RUN_ID" "$("${CLI[@]}" base-artifact-message \
    --outcome download_failed --artifact-name "$NAME" --workflow "$WORKFLOW" \
    --base-sha "$BASE" --branch "$BRANCH" --run-id "$RUN_ID")" >> "$GITHUB_OUTPUT"
  _finish
}
gh api "repos/$REPO/actions/artifacts/$ARTIFACT_ID/zip" > "$WORK/artifact.zip" 2>"$WORK/err" \
  || { cat "$WORK/err" >&2; _download_failed "downloading artifact $ARTIFACT_ID failed."; }
mkdir -p "${INPUT_DESTINATION:?}"
DEST=$(mktemp -d "$INPUT_DESTINATION/artifact.XXXXXX")
"${CLI[@]}" extract-artifact "$WORK/artifact.zip" "$DEST" \
  --max-total-bytes 4294967296 --max-entry-bytes 4294967296 \
  || _download_failed "artifact $ARTIFACT_ID could not be extracted safely."
cat "$WORK/resolve.out" >> "$GITHUB_OUTPUT"
echo "artifact-path=$DEST" >> "$GITHUB_OUTPUT"
_finish
