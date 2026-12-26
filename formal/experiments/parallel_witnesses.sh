# shellcheck shell=bash
# Source this in a CI step that runs many independent single-threaded
# witnesses. It replaces `python` with a function that runs each call in the
# background, at most one per CPU; `finish_witnesses` waits for all of them and
# fails if any failed. Call it before a command that reads an earlier output,
# and as the step's last witness command: without it, failures go unreported.
#
# A failure is recorded in a file, not in a `wait -n` status, so it survives
# subshells and pipelines.

# With WITNESS_SLICE=NUMBER/PARTS it runs every PARTS-th call, starting from
# NUMBER modulo PARTS. Only for a step whose calls do not read each other's
# output; consecutive pull requests take consecutive parts. A pull request that
# changes an experiment, or whose changes git cannot list, runs every call.

witness_slots=$(nproc)
witness_slice=${WITNESS_SLICE:-0/1}
witness_calls=0
if [[ "$witness_slice" != */1 ]]; then
  witness_changes=$(git diff --name-only HEAD^1 HEAD) || witness_changes=formal/experiments/
  if grep -q '^formal/experiments/' <<< "$witness_changes"; then
    witness_slice=0/1
  fi
fi
witness_failures=$(mktemp)

python() {
  local turn=$(( (witness_calls++ - ${witness_slice%/*}) % ${witness_slice#*/} ))
  if (( turn != 0 )); then
    return 0
  fi
  while (( $(jobs -rp | wc -l) >= witness_slots )); do
    # bash before 4.3, as on macOS, has no `wait -n`.
    if (( BASH_VERSINFO[0] * 100 + BASH_VERSINFO[1] >= 403 )); then
      wait -n || true
    else
      sleep 0.1
    fi
  done
  # Not `command python || ...`: under `set -e`, bash 3.2 ends the subshell at
  # the failed `command`, and the failure is never recorded.
  {
    set +e
    command python "$@"
    (( $? == 0 )) || printf 'python %s\n' "$*" >> "$witness_failures"
  } &
}

finish_witnesses() {
  wait
  if [[ -s "$witness_failures" ]]; then
    echo "::error::$(wc -l < "$witness_failures") witness command(s) failed:"
    cat "$witness_failures"
    return 1
  fi
}
