#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# bash formal/experiments/data_replay.sh OUT [gcc|clang]
# Build and run only the fresh local fixtures. The unsupported controls
# are input to the Lean reader alone.
set -euo pipefail
out=${1:?expected an output directory}
compiler=${2:-gcc}
python=${PYTHON:-python3}
mkdir -p -- "$out"
out=$(cd -- "$out" && pwd)
cd "$(dirname "$0")/../.."

(cd formal/lean && lake build AbiLean.DataContract AbiLean.DataBound)
"$python" -B -m formal.experiments.data_relocation --out "$out/images" --compiler "$compiler" --check-lean
"$python" -B -m formal.experiments.data_residues --out "$out/residues" --compiler "$compiler"
for lang in c17 c++17; do
  "$python" -B -m formal.experiments.data_witness "$out/images/$lang" "$out/$lang.lean"
done
cmp "$out/c17.lean" "$out/c++17.lean"
cp "$out/c17.lean" "$out/DataWitness.lean"
cd formal/lean
lake env lean -j1 -s 131072 "$out/DataWitness.lean"
