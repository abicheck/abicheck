#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# After origin_kernel.sh, run the controlled Linux captures and replay checks.
set -euo pipefail
out=${1:?expected a new output directory}
compiler=${2:-gcc}
if [[ $out != /* ]]; then out=$PWD/$out; fi
cd "$(dirname "$0")/../.."
mkdir "$out"
python=${PYTHON:-python3}
"$python" -B -m formal.experiments.origin_native --compiler "$compiler" --out "$out/native"
"$python" -B -m formal.experiments.origin_compare "$out/native" --out "$out/checked.json" --negative
(cd formal/lean && lake env lean --run OriginTable.lean -- "$out/checked.json")
