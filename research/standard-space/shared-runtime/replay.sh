#!/usr/bin/env bash
# GCC/glibc Linux ELF. Freeze DSO A and the executable; replace only DSO B.
set -eu
if [[ $# == 0 ]]; then
    work=$(mktemp -d)
    trap 'rm -rf "$work"' EXIT
else
    work=$(realpath "$1")
    mkdir "$work"
fi
cd "$work"
cat > shared.hpp <<'CPP'
extern "C" int initialize();
inline int& shared_static() { static int value = initialize(); return value; }
inline thread_local int tls_value = 0;
CPP
cat > library.cc <<'CPP'
#include "shared.hpp"
#define API extern "C" __attribute__((visibility("default")))
#ifdef LIB_A
API int* static_a() { return &shared_static(); }
API int* tls_a() { return &tls_value; }
#else
API int* static_b() { return &shared_static(); }
API int* tls_b() { return &tls_value; }
#endif
CPP
cat > client.cc <<'CPP'
#include <cstdio>
#include <thread>
extern "C" int *static_a(), *static_b(), *tls_a(), *tls_b();
static int attempts;
extern "C" int initialize() {
    if (++attempts == 1) throw 42;
    return 17;
}
int main() {
    bool caught = false;
    try { (void)static_a(); } catch (int value) { caught = value == 42; }
    int* b = static_b();
    int* a = static_a();
    *tls_a() = 11;
    const int main_seen = *tls_b();
    int before, after;
    std::thread worker([&] {
        before = *tls_b();
        *tls_a() = 23;
        after = *tls_b();
    });
    worker.join();
    std::printf("%d %d %d %d %d %d %d %d\n", caught, attempts, a == b,
                *a == 17 && *b == 17, main_seen, before, after, *tls_a());
}
CPP
cxx=${CXX:-g++}
"$cxx" -std=c++17 -fPIC -shared -DLIB_A library.cc -o liba.so
for lane in baseline optimized private; do
    mkdir "$lane"
    flags=(-O0)
    case "$lane" in optimized) flags=(-O2);; private) flags+=(-fvisibility=hidden);; esac
    "$cxx" -std=c++17 -fPIC -shared -s "${flags[@]}" library.cc -o "$lane/libb.so"
    if [[ "$lane" == baseline ]]; then
        "$cxx" -std=c++17 -pthread -rdynamic client.cc -L. -Lbaseline -la -lb -o client
    fi
    observed=$(LD_LIBRARY_PATH="$work/$lane:$work" ./client)
    echo "$lane $observed"
    expected='1 2 1 1 11 0 23 11'
    if [[ "$lane" == private ]]; then expected='1 3 0 1 0 0 0 11'; fi
    [[ "$observed" == "$expected" ]]
done
