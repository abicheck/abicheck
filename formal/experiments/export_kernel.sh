#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Uses the committed byte literals. No native toolchain or generated facts.
set -euo pipefail
cd "$(dirname "$0")/../lean"
lake build AbiLean.ExportReplay
lake env lean -j1 -s 131072 ExportAudit.lean
lake env lean -j1 -s 131072 ExportWitness.lean
