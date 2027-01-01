#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Only fresh capture compiles and runs the built-in sources.
set -euo pipefail
if [[ $# != 1 && ( $# != 3 || $2 != --replay ) ]]; then
  echo "usage: $0 NEW_OUT [--replay ARCHIVE]" >&2
  exit 2
fi
if [[ $# == 3 ]]; then input=$(cd -- "$3" && pwd -P); fi
python=$(command -v "${PYTHON:-python3}")
if [[ $python != /* ]]; then python=$PWD/$python; fi
mkdir -- "$1"
out=$(cd -- "$1" && pwd -P)
cd "$(dirname "$0")/../.."
if [[ $# == 1 ]]; then
  input=$out/native
  "$python" -B -m formal.experiments.export_native --out "$input"
fi
"$python" -B -m formal.experiments.export_tables --archive "$input" --out "$out/ExportWitness.lean"
cd formal/lean
lake build AbiLean.ExportReplay
lake env lean -j1 -s 131072 "$out/ExportWitness.lean"
