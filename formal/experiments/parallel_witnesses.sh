# shellcheck shell=bash
# Source this in a CI step that runs many independent single-threaded
# witnesses. It replaces `python` with a function that runs each call in the
# background, at most one per CPU; `finish_witnesses` waits for all of them and
# fails if any failed. Call it before a command that reads an earlier output,
# and as the step's last witness command: without it, failures go unreported.
#
# A call leaves a file until it succeeds. That survives subshells and pipelines,
# and a call that ends in any other way, or not at all, is reported.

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
witness_pending=$(mktemp -d)

python() {
  local turn=$(( (witness_calls++ - ${witness_slice%/*}) % ${witness_slice#*/} ))
  if (( turn != 0 )); then
    return 0
  fi
  while (( $(jobs -rp | wc -l) >= witness_slots )); do
    # macOS ships bash 3.2, which has no `wait -n`.
    wait -n 2>/dev/null || sleep 0.05
  done
  local pending
  pending=$(mktemp "$witness_pending/XXXXXX")
  printf 'python %s\n' "$*" > "$pending"
  # Not `command python`: bash 3.2 leaves the shell when it fails under `set -e`,
  # even in a condition.
  {
    if "$(type -P python)" "$@"; then
      rm "$pending"
    fi
  } &
}

finish_witnesses() {
  while (( $(jobs -rp | wc -l) > 0 )); do
    wait
  done
  local failed
  failed=$(find "$witness_pending" -type f | wc -l)
  if (( failed > 0 )); then
    echo "::error::$((failed)) witness command(s) failed:"
    cat "$witness_pending"/*
    return 1
  fi
}
