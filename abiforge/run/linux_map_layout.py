"""Frozen-client Linux x86-64 array layout and value-representation campaign."""

import argparse
import itertools
import json
import os
import platform
import re
import subprocess
import tempfile
from pathlib import Path

from abiforge.checkers.abicheck import judged, snapshot

MAP = Path(__file__).resolve().parents[2] / "research/standard-space/coverage-map.md"
ROWS = ("L1", "L2", "A2", "A3", "D1", "A2×D1")


def generate(root, compiler, state, backend):
    signed, moved, wide = state
    directory = root / "".join(str(int(bit)) for bit in state)
    directory.mkdir()
    scalar = "signed char" if signed else "unsigned char"
    fields = [f"{scalar} tag;", "unsigned char sibling;"]
    if moved:
        fields.reverse()
    if wide:
        fields.append("unsigned char tail[2];")
    header = directory / "api.h"
    header.write_text(
        "struct Row { " + " ".join(fields) + " };\nextern struct Row rows[4];\n"
    )
    # Each byte has a known value, including the tail. A frozen index of one
    # stays inside the allocation for either stride in either direction.
    data = []
    for i in range(4):
        tail = f", .tail={{{210 + i},{220 + i}}}" if wide else ""
        tag = i - 16 if signed else 240 + i
        data.append(f"{{.tag={tag}, .sibling={180 + i}{tail}}}")
    library = directory / "librows.so"
    subprocess.run(
        [compiler, "-std=c17", "-shared", "-fPIC", "-s", "-x", "c", "-", "-o", library],
        cwd=directory,
        input='#include "api.h"\nstruct Row rows[4] = {' + ",".join(data) + "};",
        text=True,
        check=True,
    )
    client = directory / "client"
    # Keep a dynamic GOT import. A copy relocation would introduce a second
    # contract about executable-owned storage and obscure provider stride.
    subprocess.run(
        [compiler, "-std=c17", "-fPIC", "-x", "c", "-", "-L.", "-lrows", "-o", client],
        cwd=directory,
        text=True,
        check=True,
        input='#include "api.h"\n#include <stdio.h>\nint main(void) {'
        'printf("%d %d", rows[0].tag, rows[1].tag); }',
    )
    relocs = subprocess.check_output(["readelf", "-Wr", client], text=True)
    if not re.search(r"R_X86_64_GLOB_DAT\s+\S+\s+rows\b", relocs):
        raise ValueError("client did not import rows through the GOT")
    return client, snapshot(
        library, [header], version="1", is_cxx=False, backend=backend, gcc_options=None
    )


def expected(old, new):
    signed, moved, wide = old
    _, new_moved, new_wide = new

    def read(offset):
        index, field = divmod(offset, 4 if new_wide else 2)
        slots = [180, 240] if new_moved else [240, 180]
        value = (slots + [210, 220])[field] + index
        return value - 256 if signed and value >= 128 else value

    return [read(int(moved)), read((4 if wide else 2) + int(moved))]


def campaign(root, compiler, backend):
    states = list(itertools.product((False, True), repeat=3))
    artifacts = {s: generate(root, compiler, s, backend) for s in states}
    for old, new in itertools.product(states, repeat=2):
        client, before = artifacts[old]
        provider, after = artifacts[new]
        output = subprocess.check_output(
            [client],
            text=True,
            timeout=10,
            env={**os.environ, "LD_LIBRARY_PATH": str(provider.parent)},
        )
        verdict, _, _, findings = judged(before, after)
        yield dict(
            old=old,
            new=new,
            actual=list(map(int, output.split())),
            expected=expected(old, new),
            verdict=verdict,
            findings=sorted({(f.kind, f.symbol) for f in findings}),
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="castxml")
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        parser.error("requires Linux x86-64")
    labels = re.findall(r"^\| ([A-Z][1-4](?:×[A-Z][1-4])*) \|", MAP.read_text(), re.M)
    if len(labels) != len(set(labels)) or not set(ROWS) <= set(labels):
        raise ValueError("coverage-map IDs changed")
    labels.append("L3×C1×C3")
    with tempfile.TemporaryDirectory() as directory:
        results = list(campaign(Path(directory), args.cc, args.backend))
    report = dict(
        compiler=subprocess.check_output(
            [args.cc, "--version"], text=True
        ).splitlines()[0],
        evidence="headers.stripped",
        backend=args.backend,
        map={
            key: "sampled" if key in ROWS else "outside this campaign" for key in labels
        },
        states=["signed_tag", "tag_at_offset_one", "four_byte_stride"],
        results=results,
    )
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    for row in results:
        if row["actual"] != row["expected"]:
            raise ValueError(row)
        if row["old"] == row["new"]:
            if row["verdict"] != "NO_CHANGE" or row["findings"]:
                raise ValueError(row)
        else:
            required = set()
            if row["old"][0] != row["new"][0]:
                required.add(("TYPE_FIELD_TYPE_CHANGED", "Row"))
            if row["old"][1] != row["new"][1]:
                required.add(("TYPE_FIELD_OFFSET_CHANGED", "Row"))
            if row["old"][2] != row["new"][2]:
                required.update(
                    {("SYMBOL_SIZE_CHANGED", "rows"), ("TYPE_SIZE_CHANGED", "Row")}
                )
            if row["verdict"] != "BREAKING" or not required.issubset(row["findings"]):
                raise ValueError(row)


if __name__ == "__main__":
    main()
