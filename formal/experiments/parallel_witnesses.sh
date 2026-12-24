# shellcheck shell=bash
# Source this in a CI step that runs many independent single-threaded
# witnesses. It replaces `python` with a function that runs each call in the
# background, at most one per CPU; `finish_witnesses` waits for all of them and
# fails if any failed. Call it before a command that reads an earlier output,
# and as the step's last witness command: without it, failures go unreported.
#
# A failure is recorded in a file, not in a `wait -n` status, so it survives
# subshells and pipelines.

witness_slots=$(nproc)
witness_failures=$(mktemp)

python() {
  while (( $(jobs -rp | wc -l) >= witness_slots )); do
    wait -n || true
  done
  { command python "$@" || printf 'python %s\n' "$*" >> "$witness_failures"; } &
}

finish_witnesses() {
  wait
  if [[ -s "$witness_failures" ]]; then
    echo "::error::$(wc -l < "$witness_failures") witness command(s) failed:"
    cat "$witness_failures"
    return 1
  fi
}
