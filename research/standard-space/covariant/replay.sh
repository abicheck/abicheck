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

# Isolate a synthetic covariant-result ABI fault. Only replace the virtual
# table's reference to the adjusting thunk with the same method's raw entry.
mkdir bypass
"$cxx" -std=c++17 -fPIC -O0 -S provider.cc -o provider.s
python3 - <<'PY'
from pathlib import Path
import re
path = Path("provider.s")
pattern = r"(?m)^(\s*\.quad\s+)_ZTch0_h[0-9]+_N4Impl3getEb$"
source, count = re.subn(pattern, r"\g<1>_ZN4Impl3getEb", path.read_text())
if count != 1:
    raise ValueError(f"expected one GCC Itanium covariant slot, found {count}")
Path("bypass.s").write_text(source)
PY
"$cxx" -shared bypass.s -o bypass/libprobe.so
observed=$(LD_LIBRARY_PATH="$dir/bypass" ./client)
echo "bypass $observed"
[[ "$observed" == '0 1 1' ]]
