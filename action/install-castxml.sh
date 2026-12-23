#!/usr/bin/env bash
# Install the verified conda-forge CLI and runtime without modifying system Python.
set -euo pipefail

readonly CASTXML_TAG="v0.9.0"
readonly EXPECTED_CASTXML_VERSION="0.9.0"
readonly EXPECTED_BUNDLED_CLANG_VERSION="20.1.8"
readonly MIN_BUNDLED_CLANG_MAJOR=18

fail() {
  echo "::error::$*" >&2
  exit 1
}

[ "$(uname -s)" = "Linux" ] || fail "The pinned installer currently supports Linux only. Use Homebrew/conda-forge on this platform."
[ -r /etc/os-release ] || fail "Cannot identify this Linux distribution (/etc/os-release is missing)."
# shellcheck disable=SC1091
. /etc/os-release
[ "${ID:-}" = "ubuntu" ] || fail "The pinned CastXML assets are validated for Ubuntu; detected ${ID:-unknown}."

case "${VERSION_ID:-}:$(uname -m)" in
  22.04:x86_64|24.04:x86_64)
    asset=linux-64
    sha256="366cd9cd8be14df1ab8ed50352a82111082a36686b2d389fdb79a92c3fafb3e3"
    ;;
  22.04:aarch64|22.04:arm64|24.04:aarch64|24.04:arm64)
    asset=linux-aarch64
    sha256="9f93b974adcb4d166996af969b6cd371287d1a3e52733704727884d9b74cb7a7"
    ;;
  *) fail "Unsupported Ubuntu release or architecture." ;;
esac

install_base="${ABICHECK_CASTXML_INSTALL_ROOT:-${RUNNER_TEMP:-${TMPDIR:-/tmp}}/abicheck-castxml}"
install_dir="${install_base}/${CASTXML_TAG}/${asset}"
bin_dir="${install_dir}/bin"
castxml_bin="${bin_dir}/castxml"
lock="$(dirname "${BASH_SOURCE[0]}")/castxml-${asset}.lock"

# Verify the bootstrap executable before it runs. The explicit lock pins
# every package by SHA-256 and avoids resolving against a moving index.
(
  work_dir="$(mktemp -d "${TMPDIR:-/tmp}/abicheck-castxml.XXXXXX")"
  trap 'rm -rf "$work_dir"' EXIT
  bootstrap="$work_dir/micromamba"
  cached="$install_base/downloads/micromamba-${asset}"
  if [ -f "$cached" ] && cp "$cached" "$bootstrap" &&
      printf '%s  %s\n' "$sha256" "$bootstrap" | sha256sum --check --strict --status -; then
    echo "Using verified micromamba download"
  else
    curl --fail --location --silent --show-error --retry 3 --retry-all-errors \
      --output "$bootstrap" \
      "https://github.com/mamba-org/micromamba-releases/releases/download/2.9.0-0/micromamba-${asset}"
  fi
  printf '%s  %s\n' "$sha256" "$bootstrap" | sha256sum --check --strict -
  mkdir -p "$install_base/downloads"
  cp "$bootstrap" "$cached"
  chmod +x "$bootstrap"
  MAMBA_ROOT_PREFIX="$work_dir/root" "$bootstrap" create --no-rc --yes \
    --prefix "$work_dir/env" --file "$lock"
  mkdir -p "$(dirname "$install_dir")"
  rm -rf "$install_dir"
  mv "$work_dir/env" "$install_dir"
)

version_output="$("$castxml_bin" --version 2>&1)" || fail "Pinned CastXML failed its version probe."
castxml_version="$(printf '%s\n' "$version_output" | sed -nE 's/^castxml version ([^[:space:]]+).*/\1/p' | head -1)"
clang_version="$(printf '%s\n' "$version_output" | sed -nE 's/.*clang version ([^[:space:]]+).*/\1/p' | head -1)"
clang_major="${clang_version%%.*}"
[ "$castxml_version" = "$EXPECTED_CASTXML_VERSION" ] || \
  fail "Expected CastXML ${EXPECTED_CASTXML_VERSION}, got ${castxml_version:-unknown}."
[ "$clang_version" = "$EXPECTED_BUNDLED_CLANG_VERSION" ] || \
  fail "Expected bundled Clang ${EXPECTED_BUNDLED_CLANG_VERSION}, got ${clang_version:-unknown}."
[ "$clang_major" -ge "$MIN_BUNDLED_CLANG_MAJOR" ] || \
  fail "CastXML bundles Clang ${clang_major}; Clang >= ${MIN_BUNDLED_CLANG_MAJOR} is required."

export PATH="${bin_dir}:${PATH}"
if [ -n "${GITHUB_PATH:-}" ]; then
  printf '%s\n' "$bin_dir" >> "$GITHUB_PATH"
fi

printf '%s\n' "Selected CastXML: ${castxml_bin}"
printf '%s\n' "$version_output"
