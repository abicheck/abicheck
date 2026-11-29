#!/usr/bin/env bash
# Cross template-instantiation identity with the ELF version definition.
set -eu
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
cat > lib.cc <<'CPP'
template<class T> int compute(T) { return 17; }
#ifdef LONG
template int compute(long);
#else
template int compute(int);
#endif
extern "C" int sibling() { return 29; }
CPP
cat > client.cc <<'CPP'
#include <cstdio>
template<class T> int compute(T);
extern template int compute(int);
int main() { std::printf("%d\n", compute(1)); }
CPP
echo 'extern "C" int sibling(); int main() { return sibling() != 29; }' > sibling.cc
for name in old new; do
    for version in V1 V2; do
        lane="$name-$version"
        mkdir "$lane"
        echo "BASE { global: sibling; }; $version { global: _Z7compute*; local: *; } BASE;" > map
        flags=()
        if [[ "$name" == new ]]; then flags+=(-DLONG); fi
        g++ -fPIC -shared "${flags[@]}" lib.cc -Wl,--version-script=map -o "$lane/libprobe.so"
        if [[ "$lane" == old-V1 ]]; then
            g++ client.cc -L"$lane" -lprobe -o client
            g++ sibling.cc -L"$lane" -lprobe -o sibling
        fi
        LD_LIBRARY_PATH="$lane" ./sibling
        rc=0
        LC_ALL=C LD_BIND_NOW=1 LD_LIBRARY_PATH="$lane" ./client >out 2>err || rc=$?
        case "$lane" in
            old-V1) [[ "$rc" == 0 && "$(cat out)" == 17 ]];;
            new-V1) [[ "$rc" != 0 ]]; grep -q '_Z7computeIiEiT_' err;;
            *-V2) [[ "$rc" != 0 ]]; grep -q 'V1.*not found' err;;
        esac
        echo "$lane rc=$rc $(cat out err)"
    done
done
