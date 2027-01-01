#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
cd "$(dirname "$0")/../lean"
lake build AbiLean.CoverageMaximum AbiLean.CoverageLimit AbiLean.CoverageEvidence
lake env lean -j1 -s 131072 CoverageAudit.lean
