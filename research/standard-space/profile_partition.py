"""Enumerate a GCC/x86-64 C++17 representation fragment and its transitions."""
import itertools
import os
import platform
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

STATES = tuple(itertools.product((255, 256), (False, True), (False, True), (0, 2)))
SOURCE = """#include <cstdio>
#include <cstddef>
enum Code { low = 0, high = LIMIT };
struct Record { char tag; Code code; };
int main() {
    std::printf("%zu %zu %zu %zu", sizeof(Code), offsetof(Record,code),
                alignof(Record), sizeof(Record));
}
"""


def oracle(state):
    limit, short, packed, _ = state
    width = (1 if limit == 255 else 2) if short else 4
    alignment = 1 if packed else width
    extent = ((alignment + width + alignment - 1) // alignment) * alignment
    return width, alignment, alignment, extent


def measure(root, state):
    limit, short, packed, opt = state
    compiler = os.environ.get("CXX", "g++")
    flags = [f"-DLIMIT={limit}", f"-O{opt}",
             "-fshort-enums" if short else "-fno-short-enums"]
    if packed:
        flags.append("-fpack-struct=1")
    subprocess.run([compiler, "-std=c++17", *flags, "probe.cc", "-o", "probe"],
                   cwd=root, check=True)
    return tuple(map(int, subprocess.check_output([root / "probe"], text=True).split()))


def main():
    compiler = os.environ.get("CXX", "g++")
    print(platform.machine(), subprocess.check_output([compiler, "--version"], text=True).splitlines()[0])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "probe.cc").write_text(SOURCE)
        facts = {s: measure(root, s) for s in STATES}
    for state, observed in facts.items():
        if observed != oracle(state):
            raise ValueError((state, observed, oracle(state)))
    pairs = tuple(itertools.product(STATES, repeat=2))
    exact = Counter((facts[a], facts[b]) for a, b in pairs)
    masks = Counter(tuple(x != y for x, y in zip(facts[a], facts[b])) for a, b in pairs)
    print("states, profiles of facts, ordered pairs, exact classes, change masks:",
          len(STATES), len(set(facts.values())), len(pairs), len(exact), len(masks))
    for short, pack in itertools.product((False, True), repeat=2):
        a = [s for s in STATES if s[1:3] == (short, pack)]
        print(short, pack, "widths, offsets, alignments, extents", sorted({facts[s] for s in a}))
    for mask, count in sorted(masks.items()):
        print("mask", "".join(str(int(bit)) for bit in mask), count)
    for i, j in itertools.combinations(range(4), 2):
        left = {(a,b) for a,b in pairs if facts[a][i] != facts[b][i]}
        right = {(a,b) for a,b in pairs if facts[a][j] != facts[b][j]}
        print("predicates", i, j, "left-only, both, right-only",
              len(left-right), len(left & right), len(right-left))


if __name__ == "__main__":
    main()
