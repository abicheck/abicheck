#!/usr/bin/env bash
# Install the pinned DPC++ compiler (icpx -fsycl) from conda-forge into a
# prefix, with micromamba. Used by CI's sycl-dpcpp job and the cloud dev
# environment, so the real-compiler SYCL tests (tests/test_sycl_icpx.py) run.
#   scripts/install_dpcpp.sh [PREFIX]    (default /opt/dpcpp)
# Prints the bin directory to put on PATH.
set -euo pipefail
PREFIX="${1:-/opt/dpcpp}"
VERSION="2026.2.0"
runtime=("$PREFIX/conda-meta/intel-opencl-rt-$VERSION-"*.json)
if [ -x "$PREFIX/bin/icpx" ] && "$PREFIX/bin/icpx" --version | grep -q "$VERSION" \
    && [ -e "${runtime[0]}" ]; then
  echo "$PREFIX/bin"; exit 0
fi
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
curl -fsSL --retry 4 https://micro.mamba.pm/api/micromamba/linux-64/latest -o "$work/mm.tar.bz2"
tar xjf "$work/mm.tar.bz2" -C "$work" bin/micromamba
"$work/bin/micromamba" create -y -q -r "$work/root" -p "$PREFIX" -c conda-forge \
  "dpcpp_linux-64=$VERSION" "intel-opencl-rt=$VERSION" >&2
"$PREFIX/bin/icpx" --version >&2
echo "$PREFIX/bin"
