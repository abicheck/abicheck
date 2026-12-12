#!/usr/bin/env bash
# Install the pinned DPC++ compiler (icpx -fsycl) from conda-forge into a
# prefix, with micromamba. Used by CI's sycl-dpcpp job and the cloud dev
# environment, so the real-compiler SYCL tests (tests/test_sycl_icpx.py) run.
#   scripts/install_dpcpp.sh [PREFIX]    (default /opt/dpcpp)
# Set ABICHECK_INSTALL_IFX=1 to include the matching Intel Fortran compiler.
# Prints the bin directory to put on PATH.
set -euo pipefail
PREFIX="${1:-/opt/dpcpp}"
VERSION="2026.2.0"
packages=("dpcpp_linux-64=$VERSION" "intel-opencl-rt=$VERSION")
if [ "${ABICHECK_INSTALL_IFX:-}" = 1 ]; then
  packages+=("ifx_linux-64=$VERSION")
fi
runtime=("$PREFIX/conda-meta/intel-opencl-rt-$VERSION-"*.json)
if [ -x "$PREFIX/bin/icpx" ] && "$PREFIX/bin/icpx" --version | grep -q "$VERSION" \
    && [ -e "${runtime[0]}" ] \
    && { [ "${ABICHECK_INSTALL_IFX:-}" != 1 ] || [ -x "$PREFIX/bin/ifx" ]; }; then
  echo "$PREFIX/bin"; exit 0
fi
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
"$(dirname "${BASH_SOURCE[0]}")/download_micromamba_linux64.sh" "$work/micromamba"
"$work/micromamba" create -y -q -r "$work/root" -p "$PREFIX" -c conda-forge \
  "${packages[@]}" >&2
"$PREFIX/bin/icpx" --version >&2
echo "$PREFIX/bin"
