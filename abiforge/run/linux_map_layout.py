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

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.checkers.array_address import address_assertion
from abiforge.model.array_address import ADDRESS, address_witnesses
from abiforge.model.linux_coverage_map import (
    LAYOUT_AXES,
    layout_transition_coverage,
    obligations,
)

ROWS = ("L1", "L2", "A2", "A3", "D1", "A2×D1")


def generate(root, compiler, state, backend, std):
    signed, moved, stride = state
    directory = root / "".join(str(int(bit)) for bit in state)
    directory.mkdir()
    cxx = std == "c++17"
    flags = [f"-std={std}", "-x", "c++" if cxx else "c"]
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
        tag = i - 16 if signed else 240 + i
        members = [str(tag), str(180 + i)]
        if moved:
            members.reverse()
        if stride > 2:
            tail = ", ".join(str(base + i) for base in (210, 220)[: stride - 2])
            members.append("{" + tail + "}")
        data.append("{" + ", ".join(members) + "}")
    library = directory / "librows.so"
    subprocess.run(
        [compiler, *flags, "-shared", "-fPIC", "-s", "-", "-o", library],
        cwd=directory,
        input=(
            '#include "api.h"\n#include <stddef.h>\n'
            + ("static_assert" if cxx else "_Static_assert")
            + f'(sizeof(struct Row) == {stride} && offsetof(struct Row, tag) == {int(moved)}, "layout");\n'
            + "struct Row rows[7] = {"
            + ",".join(data)
            + "};"
        ),
        text=True,
        check=True,
    )
    client = directory / "client"
    # Keep a dynamic GOT import. A copy relocation would introduce a second
    # contract about executable-owned storage and obscure provider stride.
    subprocess.run(
        [compiler, *flags, "-fPIC", "-", "-L.", "-lrows", "-o", client],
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
        library,
        [header],
        version="1",
        is_cxx=cxx,
        backend=backend,
        gcc_options=f"-std={std}",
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


def campaign(
    root, compiler, backend, std="c17", compact_clients=False, *, witnesses_only=False
):
    if witnesses_only:
        pairs = address_witnesses()
        states = list(dict.fromkeys(state for pair in pairs for state in pair))
    else:
        states = list(itertools.product(*LAYOUT_AXES.values()))
        pairs = itertools.product(states, repeat=2)
    artifacts = {s: generate(root, compiler, s, backend, std) for s in states}
    providers = (
        {
            s: (client.parent / "librows.so").read_bytes()
            for s, (client, _) in artifacts.items()
        }
        if compact_clients
        else {}
    )
    executions = {}
    for old, new in pairs:
        client, before = artifacts[old]
        provider, after = artifacts[new]
        key = (old, providers.get(new))
        if compact_clients and key in executions:
            source, output = executions[key]
        else:
            source = new
            output = subprocess.check_output(
                [client],
                text=True,
                timeout=10,
                env={**os.environ, "LD_LIBRARY_PATH": str(provider.parent)},
            )
            if compact_clients:
                executions[key] = (source, output)
        judgement = CHECKER.judge(before, after)
        verdict, findings = judgement.verdict, judgement.findings
        actual = list(map(int, output.split()))
        predicted = expected(old, new)
        assessment = ADDRESS.assess(
            oracle_matches=actual == predicted,
            checker=address_assertion(old, new).judge(findings),
        )
        yield dict(
            old=old,
            new=new,
            **({"client_provider": source} if compact_clients else {}),
            actual=actual,
            expected=predicted,
            compatibility_check=assessment.receipt(),
            verdict=verdict,
            findings=sorted({(f.kind, f.symbol) for f in findings}),
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--std", choices=("c17", "c++17"), default="c17")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="castxml")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--address-witnesses",
        action="store_true",
        help="only the two Lean witnesses for ignored offset or stride (no full coverage claim)",
    )
    selection.add_argument(
        "--compact-clients",
        action="store_true",
        help="reuse a frozen client run for byte-identical provider DSOs",
    )
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        parser.error("requires Linux x86-64")
    labels = obligations()
    if not set(ROWS) <= labels.keys():
        raise ValueError("coverage-map IDs changed")
    with tempfile.TemporaryDirectory() as directory:
        results = list(
            campaign(
                Path(directory),
                args.cc,
                args.backend,
                args.std,
                args.compact_clients,
                witnesses_only=args.address_witnesses,
            )
        )
    if args.address_witnesses:
        coverage = {
            "map_obligations": ["A2", "A3"],
            "observation": "change in the member address function",
            "model_faults": ["ignoreOffset", "ignoreStride"],
            "directed_transitions": len(results),
            "theorem": "AbiLean.CompatibilityBasis.ArrayAddress.minimum_transitions",
            "checker_transfer": "unproved",
        }
        sampled = coverage["map_obligations"]
    else:
        coverage = layout_transition_coverage(results)
        sampled = ROWS
    report = dict(
        compiler=subprocess.check_output(
            [args.cc, "--version"], text=True
        ).splitlines()[0],
        standard=args.std,
        target=subprocess.check_output([args.cc, "-dumpmachine"], text=True).strip(),
        coverage=coverage,
        selection="address-witnesses" if args.address_witnesses else "full",
        evidence="headers.stripped",
        backend=args.backend,
        map={
            key: "sampled" if key in sampled else "outside this campaign"
            for key in labels
        },
        states=list(LAYOUT_AXES),
        results=results,
    )
    for row in results:
        if row["compatibility_check"]["status"] != "pass":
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

    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
