#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# bash formal/experiments/seal_replay.sh OUT [gcc|clang]
set -euo pipefail
out=${1:?expected a new output directory}
compiler=${2:-gcc}
if [[ $out != /* ]]; then out=$PWD/$out; fi
cd "$(dirname "$0")/../.."
(cd formal/lean && lake build AbiLean.SealProjection AbiLean.SealNames)
python=${PYTHON:-python3}
"$python" -B -m formal.experiments.seal_campaign --out "$out" --compiler "$compiler"
"$python" -B -m formal.experiments.seal_compare "$out" --out "$out/checked.json"
for lang in c17 c++17; do
  "$python" -B -m formal.experiments.seal_controls "$out/$lang"
done
"$python" -B -m formal.experiments.seal_negative "$out/c17"
