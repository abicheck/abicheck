# SPDX-License-Identifier: Apache-2.0
"""Extra C clients for ten Linux x86-64 L2 edits with silent default clients."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from abiforge.model.upgrade_c import BITFIELD_CLIENT, CLIENTS, SourceClient
from abiforge.run.harness import Built

EDITS = frozenset(CLIENTS) | {
    "field_became_bitfield",
    "record_became_packed",
    "var_alignment_raised",
}


def _compile(
    side: Built, body: str, *options: str, check: bool = True
) -> subprocess.CompletedProcess[str]:
    process = subprocess.run(
        [
            "gcc",
            "-std=c17",
            "-O2",
            "-g0",
            "-I",
            str(side.header.parent.resolve()),
            "-Werror=incompatible-pointer-types",
            "-Wno-deprecated-declarations",
            "-fdiagnostics-color=never",
            "-fdiagnostics-show-option",
            "-x",
            "c",
            "-",
            "-x",
            "none",
            *options,
        ],
        input=f'#include <stddef.h>\n#include <{side.header.name}>\n#line 1 "client.c"\n{body}\n',
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, "LC_ALL": "C"},
    )
    if check and process.returncode:
        raise ValueError(f"client compile failed: {process.stderr}")
    return process


def _source(client: SourceClient, old: Built, new: Built) -> dict[str, object]:
    _compile(old, client.frozen, "-fsyntax-only")
    _compile(new, client.adapted, "-fsyntax-only")
    replay = _compile(new, client.frozen, "-fsyntax-only", check=False)
    errors = [line for line in replay.stderr.splitlines() if "error:" in line]
    if (
        replay.returncode != 1
        or len(errors) != 1
        or not errors[0].startswith("client.c:1:")
        or client.diagnostic not in errors[0]
    ):
        raise ValueError(
            f"expected rejection of {client.frozen!r}, got {replay.stderr!r}"
        )
    return {
        "outcome": "source-break",
        "reason": client.reason,
        "client": client.frozen,
        "diagnostic": errors[0],
        "adapted": client.adapted,
    }


def _run(side: Built, executable: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [executable.resolve(), *args],
        env={
            "LD_LIBRARY_PATH": str(side.so.parent.resolve()),
            "LD_BIND_NOW": "1",
            "LC_ALL": "C",
        },
        capture_output=True,
        text=True,
        timeout=30,
    )


def _bitfield(old: Built, new: Built, root: Path) -> dict[str, object]:
    # A changed layout could put the foreign reads out of bounds. Refuse
    # the replay first if the two header descriptions no longer fit it.
    for side in old, new:
        _compile(
            side,
            "_Static_assert(sizeof(struct flags) == 12 && _Alignof(struct flags) == 4 "
            '&& offsetof(struct flags, c) == 8, "record shape");',
            "-fsyntax-only",
        )
    binary = root / "flags-client"
    subprocess.run(
        ["gcc", "-x", "assembler", "-", "-x", "none", str(old.so), "-o", binary],
        input=BITFIELD_CLIENT,
        text=True,
        check=True,
        timeout=30,
    )
    results = []
    for side in old, new:
        responses = [_run(side, binary, *(["input"] * index)) for index in range(3)]
        results.append([p.returncode for p in responses])
    if results != [[27, 18, 17], [11, 2, 17]]:
        raise ValueError(f"unexpected signed bit-field results {results}")
    return {
        "outcome": "binary-break",
        "reason": "The old record's b is truncated or sign-extended. A fitting value still works.",
        "inputs": [17, 8, 7],
        "old": results[0],
        "new": results[1],
    }


def _packed(old: Built, new: Built) -> dict[str, object]:
    # ctx_a is the only consumer of ctx inside the fixture, and reads
    # exactly the prefix that packing leaves in place.
    for side, size, alignment, offset in ((old, 8, 4, 4), (new, 5, 1, 1)):
        _compile(
            side,
            f"_Static_assert(sizeof(struct ctx) == {size} && _Alignof(struct ctx) == {alignment} "
            f'&& offsetof(struct ctx, a) == 0 && offsetof(struct ctx, b) == {offset}, "ctx layout");',
            "-fsyntax-only",
        )
    return {
        "outcome": "layout-only",
        "reason": "The b offset moves but the provider only reads a at offset zero.",
        "size_bytes": [8, 5],
        "b_offset_bytes": [4, 1],
    }


def _aligned(old: Built, new: Built, root: Path) -> dict[str, object]:
    for side, alignment in ((old, 16), (new, 64)):
        _compile(
            side,
            f'_Static_assert(__alignof__(g_al) == {alignment}, "object alignment");',
            "-fsyntax-only",
        )
    binary = root / "copy-client"
    _compile(
        old,
        '#include <stdio.h>\nint main(void) { printf("%p %d\\n", (void *)&g_al, g_al); return 0; }',
        "-fno-pie",
        "-no-pie",
        str(old.so),
        "-o",
        str(binary),
    )
    relocations = subprocess.check_output(
        ["readelf", "-Wr", binary], text=True, timeout=30
    )
    copies = [
        int(words[0], 16)
        for line in relocations.splitlines()
        if len(words := line.split()) >= 5
        and words[2] == "R_X86_64_COPY"
        and words[4].partition("@")[0] == "g_al"
    ]
    if len(copies) != 1 or copies[0] % 16:
        raise ValueError(
            f"expected a 16-byte aligned COPY relocation for g_al, got {copies}"
        )
    for side in old, new:
        replay = _run(side, binary)
        replay.check_returncode()
        if replay.stdout.split() != [hex(copies[0]), "5"]:
            raise ValueError(f"unexpected copy address or value {replay.stdout!r}")
    return {
        "outcome": "layout-only",
        "reason": "The old executable sets the copy address. Both loads still return 5.",
        "alignment_bytes": [16, 64],
        "copy_meets_new_alignment": copies[0] % 64 == 0,
    }


def witness(edit: str, old: Built, new: Built, root: Path) -> dict[str, object]:
    """Exercise the actual checklist pair without consulting either snapshot."""
    if edit in CLIENTS:
        return _source(CLIENTS[edit], old, new)
    if edit == "field_became_bitfield":
        return _bitfield(old, new, root)
    if edit == "record_became_packed":
        return _packed(old, new)
    if edit == "var_alignment_raised":
        return _aligned(old, new, root)
    raise ValueError(f"unknown C upgrade edit {edit!r}")
