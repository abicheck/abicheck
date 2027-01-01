#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Compile the pinned images and the abstract coverage proofs without executing ELF.
set -euo pipefail
if (( $# > 1 )) || [[ $# == 1 && $1 != --reuse-seal ]]; then
  echo "usage: bash discover_kernel.sh [--reuse-seal]" >&2
  exit 2
fi
cd "$(dirname "$0")/../lean"
if [[ ${1:-} != --reuse-seal ]]; then
  bash ../experiments/seal_kernel.sh
fi
lake build AbiLean.DiscoverExit AbiLean.DiscoverHandles AbiLean.DiscoverLimit
lake env lean -j1 -s 131072 DiscoverInspect.lean
for name in DiscoverKinds DiscoverPinned DiscoverClosed DiscoverMismatch DiscoverAmbiguity DiscoverIdentity DiscoverPayload DiscoverBits DiscoverExact DiscoverRename; do
  lake env lean -j1 -s 131072 -o ".lake/build/lib/$name.olean" "$name.lean"
done
lake env lean -j1 -s 131072 DiscoverAudit.lean
