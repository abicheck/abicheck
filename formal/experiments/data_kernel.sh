#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# No Python, compilation of native fixtures or execution of ELF inputs.
set -euo pipefail
cd "$(dirname "$0")/../lean"
lake build AbiLean.DataExit AbiLean.DataCover AbiLean.DataEdit
lake env lean DataInspect.lean
for name in DataWitness DataRealized DataSharp; do
  lake env lean -j1 -s 131072 -o ".lake/build/lib/$name.olean" "$name.lean"
done
lake env lean DataAudit.lean
