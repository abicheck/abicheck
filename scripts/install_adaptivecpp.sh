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
# Match the pinned bootstrap in install_dpcpp.sh.
curl --proto '=https' --proto-redir '=https' -fsSL --retry 4 \
  https://github.com/mamba-org/micromamba-releases/releases/download/2.10.0-0/micromamba-linux-64 -o "$work/micromamba"
printf '%s  %s\n' 701f39c06f8e6a670a0e186c8479b9e5c0502a2f0cda6cef65d83bdd2875e8bd "$work/micromamba" | sha256sum -c - >&2
chmod +x "$work/micromamba"
"$work/micromamba" create -y -q -r "$work/root" -p "$PREFIX" -c conda-forge \
  "adaptivecpp=$VERSION=cpu_llvm19*" >&2
echo "$PREFIX/bin"
