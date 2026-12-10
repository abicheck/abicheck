#!/usr/bin/env bash
# Download and verify the repository's pinned Linux x86-64 micromamba.
set -euo pipefail

dest="${1:?usage: download_micromamba_linux64.sh DESTINATION}"
readonly version="2.9.0-0"
readonly sha256="366cd9cd8be14df1ab8ed50352a82111082a36686b2d389fdb79a92c3fafb3e3"

curl --fail --silent --show-error --location --retry 4 --max-time 120 \
  --output "$dest" \
  "https://github.com/mamba-org/micromamba-releases/releases/download/$version/micromamba-linux-64"
printf '%s  %s\n' "$sha256" "$dest" | sha256sum --check >&2
chmod +x "$dest"
