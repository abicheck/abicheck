#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Linux x86-64, glibc, ld.bfd, Python with pyelftools, and Lake.
# bash formal/experiments/relay_replay.sh OUT [gcc|clang]
# RELAY_SKIP_KERNEL=1 skips only the two final certificate checks.
set -euo pipefail
out=${1:?expected a fresh output directory}
compiler=${2:-gcc}
python=${PYTHON:-python3}
mkdir -p -- "$out"
out=$(cd -- "$out" && pwd)
cd "$(dirname "$0")/../.."

(cd formal/lean && lake build AbiLean.RelayDeployment AbiLean.RelayAlternatives)
"$python" -B -m formal.experiments.needed_graph --out "$out/graphs" --compiler "$compiler"
"$python" -B -m formal.experiments.needed_windows --out "$out/windows" --compiler "$compiler"
"$python" -B -m formal.experiments.relay_graph --out "$out/relays" --compiler "$compiler" --check-lean
"$python" -B -m formal.experiments.relay_reject --images "$out/relays/c17" --out "$out/controls.json"

for lang in c17 c++17; do
  "$python" -B -m formal.experiments.relay_witness "$out/relays/$lang" "$out/$lang-witness.lean"
  "$python" -B -m formal.experiments.relay_sharp \
    "$out/windows/$lang" "$out/graphs/$lang" "$out/relays/$lang" "$out/$lang-sharp.lean"
done
cmp "$out/c17-witness.lean" "$out/c++17-witness.lean"
cmp "$out/c17-sharp.lean" "$out/c++17-sharp.lean"
cp "$out/c17-witness.lean" "$out/RelayWitness.lean"
cp "$out/c17-sharp.lean" "$out/RelaySharp.lean"

if [[ ${RELAY_SKIP_KERNEL:-0} == 1 ]]; then
  echo "C17 and C++17 certificates match. Skipped both final kernel checks."
  exit 0
fi
cd formal/lean
lake env lean -j1 -s 131072 "$out/RelayWitness.lean"
lake env lean -j1 -s 131072 "$out/RelaySharp.lean"
