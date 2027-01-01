#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# bash formal/experiments/discover_replay.sh NEW_OUT [gcc|clang]
set -euo pipefail
out=${1:?expected a new output directory}
compiler=${2:-gcc}
if [[ $out != /* ]]; then out=$PWD/$out; fi
cd "$(dirname "$0")/../.."
mkdir "$out"
(cd formal/lean && lake build AbiLean.DiscoverExit)
python=${PYTHON:-python3}
"$python" -B -m formal.experiments.seal_campaign --discovery --out "$out/native" --compiler "$compiler"
"$python" -B -m formal.experiments.discover_compare "$out/native" --out "$out/checked.json"
"$python" -B -m formal.experiments.discover_negative "$out/native/c17"
"$python" -B -m formal.experiments.discover_pairs --out "$out/pairs" --compiler "$compiler"
"$python" -B -m formal.experiments.discover_overflow --out "$out/overflow" --compiler "$compiler"
"$python" -B -m formal.experiments.discover_rename --pairs "$out/pairs" --out "$out/rename.json"
