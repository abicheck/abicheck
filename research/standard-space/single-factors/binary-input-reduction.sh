#!/usr/bin/env bash
# Replay on Linux x86-64 with GCC and abicheck on PATH.
set -eu
case "$#:${1:-}" in
    0:) compact=false ;;
    1:--compact) compact=true ;;
    *) echo "usage: bash $0 [--compact]" >&2; exit 2 ;;
esac
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
mkdir old
cat > client.cc <<'CPP'
template<int> struct Tag {};
int probe(Tag<16>);
int main() { return probe({}) == 7 ? 0 : 1; }
CPP
for value in 16 17; do
    case "$value" in
        16) literals=(16 020 0x10 0b10000) ;;
        17) literals=(17 021 0x11 0b10001) ;;
    esac
    for literal in "${literals[@]}"; do
        for warning in -Wall -Wextra; do
            printf 'template<int> struct Tag {}; int probe(Tag<%s>) { return 7; }\n' "$literal" > provider.cc
            g++ -std=c++23 -g0 -O2 -fPIC -shared "$warning" provider.cc -o libprobe.so
            if [[ ! -f old/libprobe.so ]]; then
                cp libprobe.so old/
                g++ -std=c++23 client.cc -Lold -lprobe -o client
            fi
            reference="value-$value.so"
            if [[ -f "$reference" ]]; then
                cmp "$reference" libprobe.so
                if [[ "$compact" == true ]]; then continue; fi
            else
                cp libprobe.so "$reference"
            fi
            status=0
            LD_BIND_NOW=1 LD_LIBRARY_PATH=. ./client 2>loader.log || status=$?
            verdict=0
            abicheck compare old/libprobe.so libprobe.so >checker.log || verdict=$?
            if [[ "$value" == 16 ]]; then
                test "$status" = 0 && test "$verdict" = 0 || exit 1
            else
                test "$status" != 0 && grep -Fq '_Z5probe3TagILi16EE' loader.log && test "$verdict" = 4 || exit 1
            fi
            printf '%s %s %s %s %s\n' "$literal" "$warning" "$(sha256sum libprobe.so | cut -d' ' -f1)" "$status" "$verdict"
        done
    done
done
