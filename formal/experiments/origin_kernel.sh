#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Rebuild discovery first unless its standalone modules were just checked.
set -euo pipefail
if (( $# > 1 )) || [[ $# == 1 && $1 != --reuse-discover ]]; then
  echo "usage: bash origin_kernel.sh [--reuse-discover]" >&2
  exit 2
fi
cd "$(dirname "$0")/../lean"
if [[ ${1:-} != --reuse-discover ]]; then
  bash ../experiments/discover_kernel.sh
fi
lake build AbiLean.OriginAlternate AbiLean.OriginUnique
lake env lean -j1 -s 131072 OriginInspect.lean
for name in OriginClosed OriginViews OriginMatrix OriginLimit; do
  lake env lean -j1 -s 131072 -o ".lake/build/lib/$name.olean" "$name.lean"
done
lake env lean -j1 -s 131072 OriginTable.lean
lake env lean -j1 -s 131072 OriginAudit.lean
