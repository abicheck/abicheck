#!/usr/bin/env bash
# Run compare-clients and publish the matrix gate this invocation wrote.
#
# usage: run-compare-clients.sh <python> <reports> <compare-clients args...>
#
# Never deletes anything: <reports>/gate.json may be a caller input (the CLI
# rejects that collision itself). A gate.json without this run's token is
# stale and is published as `fail`; so is a run that wrote none.
set -euo pipefail

py="${1:?usage: run-compare-clients.sh <python> <reports> <args...>}"
reports="${2:?usage: run-compare-clients.sh <python> <reports> <args...>}"
shift 2

# A token unique to this run: compare-clients copies it into gate.json, and
# only a gate carrying it is published (timestamps can be forged or skewed).
run_id="$$-$RANDOM$RANDOM$RANDOM-$(date +%s%N 2>/dev/null || date +%s)"
set +e
ABICHECK_GATE_RUN_ID="$run_id" "$py" -I -m abicheck compare-clients "$@"
code=$?
set -e
gate="$("$py" -I -c '
import json, sys
try:
    doc = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    doc = {}
ok = isinstance(doc, dict) and doc.get("run_id") == sys.argv[2]
print(doc.get("status", "fail") if ok else "fail")
' "$reports/gate.json" "$run_id" 2>/dev/null || echo fail)"
echo "gate=$gate" >> "${GITHUB_OUTPUT:-/dev/null}"
exit "$code"
