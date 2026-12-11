#!/usr/bin/env bash
# Prepare the native GCC fact plugin a client matrix needs, before analysis.
#
# usage: prepare-gcc-plugin.sh <python> <matrix>
#
# Asks abicheck which native GCC compilers the matrix's selected profiles use
# (`project prepare-frontends --list-gcc`). A matrix whose profiles select
# CastXML/Clang/SYCL only needs nothing, so this exits without touching the
# runner. Otherwise, on a Debian/Ubuntu runner, it installs each missing
# gcc-N-plugin-dev package, then builds (or reuses) a plugin and proves it
# loads in that exact GCC. Failures name the compiler and the missing
# dependency. Capture and comparison share the plugin through the user cache.
set -euo pipefail

py="${1:?usage: prepare-gcc-plugin.sh <python> <matrix>}"
matrix="${2:?usage: prepare-gcc-plugin.sh <python> <matrix>}"

needed="$("$py" -I -m abicheck project prepare-frontends "$matrix" --list-gcc)"
if [[ -z "$needed" ]]; then
  echo "No native GCC profile selected; skipping GCC plugin preparation."
  exit 0
fi
# Tab-separated: a compiler path may contain spaces.
while IFS=$'\t' read -r compiler package; do
  [[ -n "$compiler" ]] || continue
  # A compatible plugin already installed for this compiler (user cache,
  # GCC's plugin dir or ABICHECK_GCC_PLUGIN) needs no plugin-dev headers.
  if "$py" -I -c 'import sys; from abicheck.workflows.client_frontends import ensure_gcc_plugin; ensure_gcc_plugin(sys.argv[1])' "$compiler" >/dev/null 2>&1; then
    echo "Reusing the installed GCC plugin for $compiler"
    continue
  fi
  plugin_dir="$("$compiler" -print-file-name=plugin)"
  if [[ ! -f "$plugin_dir/include/gcc-plugin.h" ]]; then
    if command -v apt-get >/dev/null 2>&1; then
      echo "Installing $package for $compiler"
      sudo_cmd=()
      if [[ "$(id -u)" != 0 ]]; then sudo_cmd=(sudo); fi
      ${sudo_cmd[@]+"${sudo_cmd[@]}"} apt-get install -y --no-install-recommends "$package" \
        || { ${sudo_cmd[@]+"${sudo_cmd[@]}"} apt-get update && ${sudo_cmd[@]+"${sudo_cmd[@]}"} apt-get install -y --no-install-recommends "$package"; }
    else
      echo "::error::$compiler needs $package (GCC plugin headers); install it or set ABICHECK_GCC_PLUGIN." >&2
      exit 1
    fi
  fi
done <<< "$needed"
"$py" -I -m abicheck project prepare-frontends "$matrix" --build-gcc-plugin
