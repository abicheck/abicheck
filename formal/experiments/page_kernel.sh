#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# The first proof supplies all normal returns. No native ELF files run.
set -euo pipefail
cd "$(dirname "$0")/../lean"
bash ../experiments/data_kernel.sh
lake build AbiLean.PageCertificate AbiLean.PageGroups \
    AbiLean.PageOrder AbiLean.PageRefinement
lake env lean PageInspect.lean
for name in PageWitness PageRealized PageMinimum; do
  lake env lean -j1 -s 131072 -o ".lake/build/lib/$name.olean" "$name.lean"
done
lake env lean PageAudit.lean
