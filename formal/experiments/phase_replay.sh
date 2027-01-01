#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# bash formal/experiments/phase_replay.sh OUT [gcc|clang]
set -euo pipefail
out=${1:?expected a new output directory}
compiler=${2:-gcc}
if [[ $out != /* ]]; then out=$PWD/$out; fi
cd "$(dirname "$0")/../.."
(cd formal/lean && lake build AbiLean.PhaseLimits)
python=${PYTHON:-python3}
"$python" -B -m formal.experiments.phase_snapshot --out "$out" --compiler "$compiler"
"$python" -B -m formal.experiments.phase_compare "$out" --out "$out/checked.json"
"$python" -B -m formal.experiments.phase_controls "$out"
