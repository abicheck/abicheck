#!/usr/bin/env bash
set -eu
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
here=$(cd "$(dirname "$0")" && pwd)
cp "$here"/{api.hpp,provider.cc,client.cc} "$dir"
cd "$dir"
cxx=${CXX:-g++}
for variant in baseline optimized swapped; do
    mkdir "$variant"
    flags=(-O0)
    case "$variant" in optimized) flags=(-O2);; swapped) flags+=(-DSWAP);; esac
    "$cxx" -std=c++17 -fPIC -shared "${flags[@]}" provider.cc -o "$variant/libprobe.so"
    if [[ "$variant" == baseline ]]; then
        "$cxx" -std=c++17 -O0 client.cc -Lbaseline -lprobe -o client
    fi
    observed=$(LD_LIBRARY_PATH="$dir/$variant" ./client)
    echo "$variant $observed"
    wanted='1 1 1'
    if [[ "$variant" == swapped ]]; then wanted='1 1 0'; fi
    [[ "$observed" == "$wanted" ]]
done
