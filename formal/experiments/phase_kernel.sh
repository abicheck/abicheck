#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Check the pinned theorems without running any ELF fixtures.
set -euo pipefail
if (( $# > 1 )) || [[ $# == 1 && $1 != --reuse-live ]]; then
  echo "usage: bash phase_kernel.sh [--reuse-live]" >&2
  exit 2
fi
cd "$(dirname "$0")/../lean"
if [[ ${1:-} != --reuse-live ]]; then
  bash ../experiments/live_kernel.sh
fi
lake build AbiLean.PhaseLimits AbiLean.PhaseChoices AbiLean.PhaseExists
lake env lean -j1 -s 131072 PhaseInspect.lean
for name in PhaseGuard PhaseRealized PhaseMinimum PhaseTotal; do
  lake env lean -j1 -s 131072 -o ".lake/build/lib/$name.olean" "$name.lean"
done
lake env lean -j1 -s 131072 PhaseAudit.lean
