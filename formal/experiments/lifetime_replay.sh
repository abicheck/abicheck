#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Use archived DSOs as data for a fresh native probe, or check saved captures.
set -euo pipefail
usage() {
  echo "usage: $0 NEW_OUT --origins ORIGINS" >&2
  echo "       $0 NEW_OUT --replay SAVED_NATIVE [EXPECTED_JSON]" >&2
  exit 2
}
[[ $# == 3 || $# == 4 ]] || usage
[[ $2 == --replay || ( $2 == --origins && $# == 3 ) ]] || usage
input=$(cd -- "$3" && pwd -P)
expected=${4:-}
if [[ -n $expected && $expected != /* ]]; then expected=$PWD/$expected; fi
python=$(command -v "${PYTHON:-python3}")
if [[ $python != /* ]]; then python=$PWD/$python; fi
mkdir -- "$1"
out=$(cd -- "$1" && pwd -P)
cd "$(dirname "$0")/../.."

(cd formal/lean && lake build AbiLean.LifetimeDiagnose AbiLean.FiniteViews)
if [[ $2 == --origins ]]; then
  "$python" -B -m formal.experiments.lifetime_native --origins "$input" --out "$out/native"
  input=$out/native
fi
"$python" -B -m formal.experiments.lifetime_compare "$input" --out "$out/checked.json" --negative
if [[ -n $expected ]]; then
  cmp -- "$expected" "$out/checked.json"
fi
"$python" -B -m formal.experiments.lifetime_diagnoses "$input" --out "$out/diagnoses.json"
"$python" -B -m formal.experiments.lifetime_tables "$input" "$out/checked.json" --out "$out/LifetimeTables.lean"
(cd formal/lean && lake env lean -j1 -s 131072 "$out/LifetimeTables.lean")
if [[ $2 == --origins ]]; then
  "$python" -B -m formal.experiments.lifetime_transient "$input" --out "$out/transient.json"
fi
