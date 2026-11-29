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
from abiforge.model.linux_coverage_map import obligations

ROWS = ("L1", "L2", "A2", "A3", "D1", "A2×D1")


def generate(root, compiler, state, backend):
    signed, moved, stride = state
    directory = root / "".join(str(int(bit)) for bit in state)
    directory.mkdir()
    scalar = "signed char" if signed else "unsigned char"
    fields = [f"{scalar} tag;", "unsigned char sibling;"]
    if moved:
        fields.reverse()
    if stride > 2:
        fields.append(f"unsigned char tail[{stride - 2}];")
    header = directory / "api.h"
    header.write_text(
        "struct Row { " + " ".join(fields) + " };\nextern struct Row rows[7];\n"
    )
    # Each byte has a known value, including the tail. Even the largest frozen
    # offset (3 * 4 + 1) fits the smallest provider (7 * 2 bytes).
    data = []
    for i in range(7):
        values = ", ".join(str(base + i) for base in (210, 220)[: stride - 2])
        tail = f", .tail={{{values}}}" if values else ""
        tag = i - 16 if signed else 240 + i
        data.append(f"{{.tag={tag}, .sibling={180 + i}{tail}}}")
    library = directory / "librows.so"
    subprocess.run(
        [compiler, "-std=c17", "-shared", "-fPIC", "-s", "-x", "c", "-", "-o", library],
        cwd=directory,
        input='#include "api.h"\nstruct Row rows[7] = {' + ",".join(data) + "};",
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
        'for (int i = 0; i < 4; ++i) printf("%d ", rows[i].tag); }',
    )
    relocs = subprocess.check_output(["readelf", "-Wr", client], text=True)
    if not re.search(r"R_X86_64_GLOB_DAT\s+\S+\s+rows\b", relocs):
        raise ValueError("client did not import rows through the GOT")
    return client, snapshot(
        library, [header], version="1", is_cxx=False, backend=backend, gcc_options=None
    )


def expected(old, new):
    signed, moved, stride = old
    _, new_moved, new_stride = new

    def read(offset):
        index, field = divmod(offset, new_stride)
        slots = [180, 240] if new_moved else [240, 180]
        value = (slots + [210, 220])[field] + index
        return value - 256 if signed and value >= 128 else value

    return [read(i * stride + int(moved)) for i in range(4)]


def campaign(root, compiler, backend):
    states = list(itertools.product((False, True), (False, True), (2, 3, 4)))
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
    labels = obligations()
    if not set(ROWS) <= labels.keys():
        raise ValueError("coverage-map IDs changed")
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
        states=["signed_tag", "tag_at_offset_one", "stride_bytes"],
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
