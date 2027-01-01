#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# bash formal/experiments/owner_replay.sh OUT [gcc|clang]
# Use fresh native images and the matching compiler's AliasWitness.
set -euo pipefail
out=${1:?expected an output directory}
compiler=${2:-gcc}
python=${PYTHON:-python3}
mkdir -p -- "$out/proofs"
out=$(cd -- "$out" && pwd)
cd "$(dirname "$0")/../.."

(cd formal/lean && lake build AbiLean.OwnerSearch AbiLean.AliasJson AbiLean.AliasProbes)
"$python" -B -m formal.experiments.alias_reads --compiler "$compiler" --out "$out/alias" --check-lean
"$python" -B -m formal.experiments.owner_reads --compiler "$compiler" --out "$out/images"
for lang in c17 c++17; do
  "$python" -B -m formal.experiments.owner_compare "$out/images/$lang" --out "$out/checked-$lang.json"
  "$python" -B -m formal.experiments.alias_witness "$out/alias/$lang" "$out/proofs/AliasWitness-$lang.lean"
  "$python" -B -m formal.experiments.owner_witness "$out/images/$lang" "$out/proofs/OwnerWitness-$lang.lean" \
    --alias-witness "$out/proofs/AliasWitness-$lang.lean"
done
for name in AliasWitness OwnerWitness; do
  cmp "$out/proofs/$name-c17.lean" "$out/proofs/$name-c++17.lean"
  cp "$out/proofs/$name-c17.lean" "$out/proofs/$name.lean"
done

# Expose only the project's AbiLean library and this run's generated modules.
# The project build directory can contain a different pinned AliasWitness.
cd formal/lean
imports=$(mktemp -d)
trap 'rm -rf -- "$imports"' EXIT
ln -s "$PWD/.lake/build/lib/AbiLean" "$imports/AbiLean"
for name in AliasWitness OwnerWitness; do
  lake env env LEAN_PATH="$imports" lean -j1 -s 131072 --root "$out/proofs" \
    -o "$imports/$name.olean" "$out/proofs/$name.lean"
done
