#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# bash formal/experiments/alias_replay.sh OUT [gcc|clang]
# Run only fresh fixtures and check both certificates for this compiler.
set -euo pipefail
out=${1:?expected an output directory}
compiler=${2:-gcc}
python=${PYTHON:-python3}
mkdir -p -- "$out"
out=$(cd -- "$out" && pwd)
cd "$(dirname "$0")/../.."

(cd formal/lean && lake build AbiLean.AliasProbes AbiLean.AliasJson)
"$python" -B -m formal.experiments.alias_reads --out "$out/images" --compiler "$compiler" --check-lean
"$python" -B -m formal.experiments.alias_reads --edges --out "$out/edges" --compiler "$compiler" --check-lean
"$python" -B -m formal.experiments.alias_exits --out "$out/exits" --compiler "$compiler"
"$python" -B -m formal.experiments.alias_combined --out "$out/combined" --compiler "$compiler" --check-lean
"$python" -B -m formal.experiments.alias_controls --out "$out/controls" --compiler "$compiler"
for lang in c17 c++17; do
  "$python" -B -m formal.experiments.alias_witness "$out/images/$lang" "$out/AliasWitness-$lang.lean"
  "$python" -B -m formal.experiments.alias_witness --edges "$out/edges/$lang" "$out/AliasEdges-$lang.lean"
done
cd formal/lean
for name in AliasWitness AliasEdges; do
  cmp "$out/$name-c17.lean" "$out/$name-c++17.lean"
  cp "$out/$name-c17.lean" "$out/$name.lean"
  lake env lean -j1 -s 131072 "$out/$name.lean"
done
