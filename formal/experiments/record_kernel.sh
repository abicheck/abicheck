#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
cd "$(dirname "$0")/../.."
work=$(mktemp -d)
trap 'rm -f -- "$work/RecordTables.lean"; rmdir -- "$work"' EXIT
work=$(cd -- "$work" && pwd -P)
"${PYTHON:-python3}" -B -m formal.experiments.record_tables --out "$work/RecordTables.lean"
cd formal/lean
lake build AbiLean.RecordAgreement AbiLean.RecordFamily
lake env lean -j1 -s 131072 RecordSizeControls.lean
lake env lean -j1 -s 131072 RecordAudit.lean
lake env lean -j1 -s 131072 "$work/RecordTables.lean"
