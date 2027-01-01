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
  for name in native denials; do
    "$python" -B -m "formal.experiments.record_$name" --out "$out/$name"
  done
  input=$out
fi
"$python" -B -m formal.experiments.record_tables --archive "$input" --out "$out/RecordTables.lean"
cd formal/lean
lake build AbiLean.RecordPolicy
lake env lean -j1 -s 131072 "$out/RecordTables.lean"
