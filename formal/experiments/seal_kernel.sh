#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Check the proof chain without executing any ELF fixtures.
set -euo pipefail
if (( $# > 1 )) || [[ $# == 1 && $1 != --reuse-phase ]]; then
  echo "usage: bash seal_kernel.sh [--reuse-phase]" >&2
  exit 2
fi
cd "$(dirname "$0")/../lean"
if [[ ${1:-} != --reuse-phase ]]; then
  bash ../experiments/phase_kernel.sh
fi
lake build AbiLean.SealContract AbiLean.SealFamilies AbiLean.SealNames
lake env lean -j1 -s 131072 SealInspect.lean
for module in SealGuard SealMinimum SealExamples SealClosed SealSharp; do
  lake env lean -j1 -s 131072 -o ".lake/build/lib/$module.olean" "$module.lean"
done
lake env lean -j1 -s 131072 SealAudit.lean
