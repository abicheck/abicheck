#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Check the pinned files without loading native fixtures. Only the CI
# sequence immediately after alias_kernel.sh needs --reuse-alias.
set -euo pipefail
if (( $# > 1 )) || [[ $# == 1 && $1 != --reuse-alias ]]; then
  echo "usage: bash owner_kernel.sh [--reuse-alias]" >&2
  exit 2
fi
cd "$(dirname "$0")/../lean"
lake build AbiLean.OwnerLocal AbiLean.AliasJson
lake env lean -j1 -s 131072 OwnerInspect.lean

if [[ ${1:-} != --reuse-alias ]]; then
  bash ../experiments/alias_kernel.sh
fi
for name in OwnerWitness OwnerRealized OwnerMinimum; do
  lake env lean -j1 -s 131072 -o ".lake/build/lib/$name.olean" "$name.lean"
done
lake env lean -j1 -s 131072 OwnerAudit.lean
