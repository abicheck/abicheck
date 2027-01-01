#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# No native ELF execution. The optional flag trusts the immediately preceding
# owner_kernel.sh run in this same build directory.
set -euo pipefail
if (( $# > 1 )) || [[ $# == 1 && $1 != --reuse-owner ]]; then
  echo "usage: bash live_kernel.sh [--reuse-owner]" >&2
  exit 2
fi
cd "$(dirname "$0")/../lean"
if [[ ${1:-} != --reuse-owner ]]; then
  bash ../experiments/owner_kernel.sh
fi
lake build AbiLean.LiveTrace AbiLean.AliasJson
lake env lean -j1 -s 131072 LiveInspect.lean
for name in LiveGuard LiveBoundary LiveRealized LiveMinimum; do
  lake env lean -j1 -s 131072 -o ".lake/build/lib/$name.olean" "$name.lean"
done
lake env lean -j1 -s 131072 LiveAudit.lean
