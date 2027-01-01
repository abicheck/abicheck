#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# bash formal/experiments/page_replay.sh OUT [gcc|clang]
# Build and run only the fresh local fixtures. The unsupported controls
# are input to the Lean reader alone.
set -euo pipefail
out=${1:?expected an output directory}
compiler=${2:-gcc}
python=${PYTHON:-python3}
mkdir -p -- "$out"
out=$(cd -- "$out" && pwd)
cd "$(dirname "$0")/../.."

(cd formal/lean && lake build AbiLean.PageModes)
"$python" -B -m formal.experiments.page_access --out "$out/images" --compiler "$compiler" --check-lean
"$python" -B -m formal.experiments.page_combined --out "$out/combined" --compiler "$compiler" --check-lean
for lang in c17 c++17; do
  "$python" -B -m formal.experiments.page_witness "$out/images/$lang" "$out/$lang.lean"
done
cmp "$out/c17.lean" "$out/c++17.lean"
cp "$out/c17.lean" "$out/PageWitness.lean"
cd formal/lean
lake env lean -j1 -s 131072 "$out/PageWitness.lean"
