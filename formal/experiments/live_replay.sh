#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# bash formal/experiments/live_replay.sh OUT [gcc|clang]
set -euo pipefail
out=${1:?expected a new output directory}
compiler=${2:-gcc}
if [[ $out != /* ]]; then out=$PWD/$out; fi
cd "$(dirname "$0")/../.."
(cd formal/lean && lake build AbiLean.LiveTrace AbiLean.AliasJson)
"${PYTHON:-python3}" -B -m formal.experiments.live_control --out "$out" --compiler "$compiler"
"${PYTHON:-python3}" -B -m formal.experiments.live_compare "$out" --out "$out/checked.json"
