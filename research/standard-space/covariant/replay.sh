#!/usr/bin/env bash
set -eu
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
cd "$dir"
cat > api.hpp <<'CPP'
struct Left { virtual ~Left() = default; long pad; };
struct Right { virtual ~Right() = default; long tag; };
#ifdef SWAP
struct Item : Right, Left {};
#else
struct Item : Left, Right {};
#endif
struct Source { virtual Right* get(bool empty) = 0; };
extern "C" Source* source();
extern "C" Item* item();
extern "C" Right* expected();
CPP
cat > provider.cc <<'CPP'
#include "api.hpp"
static Item obj;
struct Impl : Source { Item* get(bool empty) override { return empty ? nullptr : &obj; } };
extern "C" Source* source() { static Impl impl; return &impl; }
extern "C" Item* item() { return &obj; }
extern "C" Right* expected() { return &obj; }
CPP
cat > client.cc <<'CPP'
#include "api.hpp"
#include <cstdio>
int main() {
    auto* s = source();
    std::printf("%d %d %d\n", s->get(false) == expected(),
                s->get(true) == nullptr, static_cast<Right*>(item()) == expected());
}
CPP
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
