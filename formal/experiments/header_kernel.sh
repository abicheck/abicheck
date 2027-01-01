#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
cd "$(dirname "$0")/../.."
work=$(mktemp -d)
trap 'rm -f -- "$work/HeaderTables.lean"; rmdir -- "$work"' EXIT
work=$(cd -- "$work" && pwd -P)
"${PYTHON:-python3}" -B -m formal.experiments.header_tables --out "$work/HeaderTables.lean"
cd formal/lean
lake build AbiLean.HeaderSuite AbiLean.HeaderUnseen AbiLean.HeaderScalar
lake env lean -j1 -s 131072 HeaderControls.lean
lake env lean -j1 -s 131072 HeaderAudit.lean
lake env lean -j1 -s 131072 "$work/HeaderTables.lean"
