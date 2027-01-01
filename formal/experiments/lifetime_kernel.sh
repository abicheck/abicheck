#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
if (( $# > 1 )) || [[ $# == 1 && $1 != --reuse-origin ]]; then
  echo "usage: bash lifetime_kernel.sh [--reuse-origin]" >&2
  exit 2
fi
cd "$(dirname "$0")/../lean"
if [[ ${1:-} != --reuse-origin ]]; then
  bash ../experiments/origin_kernel.sh
fi
lake build AbiLean.LifetimeGap AbiLean.LifetimeDiagnose AbiLean.LifetimeStream AbiLean.LifetimeWindows
lake env lean -j1 -s 131072 LifetimeInspect.lean
lake env lean -j1 -s 131072 LifetimeDiagnose.lean
lake env lean -j1 -s 131072 -o .lake/build/lib/LifetimeClosed.olean LifetimeClosed.lean
lake env lean -j1 -s 131072 LifetimeAudit.lean
