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
# Use the pinned upstream release directly. The public download redirect
# has returned HTTP 500 even when the release asset is available.
curl --proto '=https' --proto-redir '=https' -fsSL --retry 4 \
  https://github.com/mamba-org/micromamba-releases/releases/download/2.10.0-0/micromamba-linux-64 -o "$work/micromamba"
printf '%s  %s\n' 701f39c06f8e6a670a0e186c8479b9e5c0502a2f0cda6cef65d83bdd2875e8bd "$work/micromamba" | sha256sum -c - >&2
chmod +x "$work/micromamba"
"$work/micromamba" create -y -q -r "$work/root" -p "$PREFIX" -c conda-forge \
  "${packages[@]}" >&2
"$PREFIX/bin/icpx" --version >&2
echo "$PREFIX/bin"
