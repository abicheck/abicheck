#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Check the pinned GCC images without running any native fixtures.
set -euo pipefail
cd "$(dirname "$0")/../lean"
lake build AbiLean.AliasProbes AbiLean.AliasJson AbiLean.AliasBasis
lake env lean AliasInspect.lean
for name in AliasWitness AliasEdges AliasRealized AliasSharp; do
  lake env lean -j1 -s 131072 -o ".lake/build/lib/$name.olean" "$name.lean"
done
lake env lean -j1 -s 131072 AliasAudit.lean
