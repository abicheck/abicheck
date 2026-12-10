#!/usr/bin/env bash
# Install the pinned AdaptiveCpp (acpp, CPU build) from conda-forge into a
# prefix, with micromamba. Used by CI's sycl-dpcpp job so the AdaptiveCpp
# SYCL tests (tests/test_sycl_acpp.py) run.
#   scripts/install_adaptivecpp.sh [PREFIX]    (default /opt/acpp)
# Prints the bin directory to put on PATH.
set -euo pipefail
PREFIX="${1:-/opt/acpp}"
VERSION="25.10.0"
installed=("$PREFIX/conda-meta/adaptivecpp-$VERSION-"*.json)
if [ -x "$PREFIX/bin/acpp" ] && [ -e "${installed[0]}" ]; then
  echo "$PREFIX/bin"; exit 0
fi
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
"$(dirname "${BASH_SOURCE[0]}")/download_micromamba_linux64.sh" "$work/micromamba"
"$work/micromamba" create -y -q -r "$work/root" -p "$PREFIX" -c conda-forge \
  "adaptivecpp=$VERSION=cpu_llvm19*" >&2
echo "$PREFIX/bin"
