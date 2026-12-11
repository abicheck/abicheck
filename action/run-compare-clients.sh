#!/usr/bin/env bash
# Run compare-clients and publish the matrix gate this invocation wrote.
#
# usage: run-compare-clients.sh <python> <reports> <compare-clients args...>
#
# Never deletes anything: <reports>/gate.json may be a caller input (the CLI
# rejects that collision itself). A gate.json not rewritten by this run is
# stale and is published as `fail`; so is a run that wrote none.
set -euo pipefail

py="${1:?usage: run-compare-clients.sh <python> <reports> <args...>}"
reports="${2:?usage: run-compare-clients.sh <python> <reports> <args...>}"
shift 2

marker="$(mktemp "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/abicheck-gate-start.XXXXXX")"
trap 'rm -f "$marker"' EXIT
# Make sure any gate written from here on has a strictly newer mtime.
sleep 0.01 2>/dev/null || sleep 1
set +e
"$py" -I -m abicheck compare-clients "$@"
code=$?
set -e
gate=fail
if [[ -f "$reports/gate.json" && "$reports/gate.json" -nt "$marker" ]]; then
  gate="$("$py" -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["status"])' "$reports/gate.json" 2>/dev/null || echo fail)"
fi
echo "gate=$gate" >> "${GITHUB_OUTPUT:-/dev/null}"
exit "$code"
