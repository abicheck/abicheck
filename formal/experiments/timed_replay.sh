#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Replay treats all ELF files as data. The other two modes run the fixed probe.
set -euo pipefail
if [[ $# != 3 || ( $2 != --replay && $2 != --fixtures && $2 != --origins ) ]]; then
  echo "usage: $0 NEW_OUT {--replay SAVED_NATIVE|--fixtures INPUTS|--origins ORIGINS}" >&2
  exit 2
fi
input=$(cd -- "$3" && pwd -P)
python=$(command -v "${PYTHON:-python3}")
if [[ $python != /* ]]; then python=$PWD/$python; fi
mkdir -- "$1"
out=$(cd -- "$1" && pwd -P)
cd "$(dirname "$0")/../.."

(cd formal/lean && lake build AbiLean.CoverageBinary AbiLean.TimedTransfer AbiLean.TimedSnapshot)
if [[ $2 != --replay ]]; then
  "$python" -B -m formal.experiments.timed_native "$2" "$input" --out "$out/native"
  input=$out/native
fi
"$python" -B -m formal.experiments.timed_tables "$input" --out "$out/TimedTables.lean"
cd formal/lean
lake env lean -j1 -s 131072 "$out/TimedTables.lean"
