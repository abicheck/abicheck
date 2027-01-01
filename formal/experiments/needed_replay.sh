#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Usage after lake build: bash formal/experiments/needed_replay.sh OUT [gcc|clang]
set -euo pipefail
out=${1:?expected a fresh output directory}
compiler=${2:-gcc}
python=${PYTHON:-python3}
mkdir -p "$out"
out=$(cd "$out" && pwd)
cd "$(dirname "$0")/../.."

"$python" -B -m formal.experiments.needed_graph --out "$out/images" --compiler "$compiler" --check-lean
"$python" -B -m formal.experiments.needed_reject --images "$out/images/c17" --out "$out/reject.json"
"$python" -B -m formal.experiments.needed_windows --out "$out/windows" --compiler "$compiler" --check-lean
for lang in c17 c++17; do
  "$python" -B -m formal.experiments.graph_witness "$out/images/$lang" "$out/$lang-graph.lean" \
    diamond changed missingDependency wrongVersion missingSymbol
  "$python" -B -m formal.experiments.needed_sharp "$out/windows/$lang" "$out/$lang-windows.lean"
done
cmp "$out/c17-graph.lean" "$out/c++17-graph.lean"
cmp "$out/c17-windows.lean" "$out/c++17-windows.lean"
cp "$out/c17-graph.lean" "$out/GraphWitness.lean"
cp "$out/c17-windows.lean" "$out/WindowWitness.lean"
cd formal/lean
lake env lean -j1 -s 131072 "$out/GraphWitness.lean"
lake env lean -j1 -s 131072 "$out/WindowWitness.lean"
