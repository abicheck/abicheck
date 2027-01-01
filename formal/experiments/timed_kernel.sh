#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
if (( $# > 1 )) || [[ $# == 1 && $1 != --reuse-lifetime ]]; then
  echo "usage: bash timed_kernel.sh [--reuse-lifetime]" >&2
  exit 2
fi
cd "$(dirname "$0")/../lean"
if [[ ${1:-} != --reuse-lifetime ]]; then
  bash ../experiments/lifetime_kernel.sh
fi
lake build AbiLean.TimedClient AbiLean.TimedTransfer AbiLean.TimedSnapshot AbiLean.TimedLoss AbiLean.TimedBreak
lake env lean -j1 -s 131072 -o .lake/build/lib/TimedClosed.olean TimedClosed.lean
lake env lean -j1 -s 131072 TimedAudit.lean
