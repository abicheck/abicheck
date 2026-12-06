#!/usr/bin/env bash
# Install the pinned AdaptiveCpp (acpp, CPU build) from conda-forge into a
# prefix, with micromamba. Used by CI's sycl-dpcpp job so the AdaptiveCpp
# SYCL tests (tests/test_sycl_acpp.py) run.
#   scripts/install_adaptivecpp.sh [PREFIX]    (default /opt/acpp)
# Prints the bin directory to put on PATH.
set -euo pipefail
PREFIX="${1:-/opt/acpp}"
VERSION="25.10.0"
if [ -x "$PREFIX/bin/acpp" ] && [ -e "$PREFIX/conda-meta" ] && ls "$PREFIX/conda-meta" | grep -q "^adaptivecpp-$VERSION-"; then
  echo "$PREFIX/bin"; exit 0
fi
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
curl -fsSL --retry 4 https://micro.mamba.pm/api/micromamba/linux-64/latest -o "$work/mm.tar.bz2"
tar xjf "$work/mm.tar.bz2" -C "$work" bin/micromamba
"$work/bin/micromamba" create -y -q -r "$work/root" -p "$PREFIX" -c conda-forge \
  "adaptivecpp=$VERSION=cpu_llvm19*" >&2
echo "$PREFIX/bin"
