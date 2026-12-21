# SPDX-License-Identifier: Apache-2.0
"""Linux x86-64 transport controls with independent compiler and ELF probes."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from abiforge.model.calibration import Pair, Source
from abiforge.model.finding import EntityClaim, EntityRef
from abiforge.model.opkit import _ENUM_SIZE

_L2 = frozenset({"B", "H"})


def enum_pair(broken: bool) -> Pair:
    """Append one enumerator just below or at the packed width boundary."""

    def provider(extra: str) -> Source:
        return Source(
            f"enum __attribute__((packed)) Mode {{ OFF, ON{extra} }};\n"
            "struct Parcel { enum Mode mode; unsigned char tail; };\n"
            "int read_tail(struct Parcel p);\n",
            '#include "api.h"\nint read_tail(struct Parcel p) { return p.tail; }\n',
        )

    def witness(old: Path, new: Path) -> str:
        width = 2 if broken else 1
        for folder, n in ((old, 1), (new, width)):
            probe = (
                '#include "api.h"\n#include <stddef.h>\n'
                f'_Static_assert(sizeof(enum Mode) == {n}, "enum width");\n'
                f'_Static_assert(offsetof(struct Parcel, tail) == {n}, "tail");\n'
                f'_Static_assert(sizeof(struct Parcel) == {2 * n}, "parcel size");\n'
            )
            result = subprocess.run(
                ["gcc", "-std=c17", "-fsyntax-only", "-x", "c", "-"],
                cwd=folder,
                input=probe,
                text=True,
                capture_output=True,
                timeout=30,
            )
            if result.returncode:
                raise RuntimeError(f"Parcel layout probe failed: {result.stderr}")
        return f"Mode width and Parcel.tail offset in bytes: 1 -> {width}"

    return Pair(
        provider(""),
        provider(f", EXT = {256 if broken else 255}"),
        EntityClaim(
            EntityRef("Mode"),
            required=broken,
            kinds=_ENUM_SIZE if broken else frozenset(),
            needs=_L2,
            why="A wider packed enum moves the next field in a by-value Parcel.",
        ),
        witness,
    )


def _argument_register(folder: Path) -> str:
    # Inspect the identity function instead of making an incompatible call.
    # Some versions of objdump --disassemble=transport start at the
    # beginning of .text on stripped DSOs (e.g. <transport-0xc0>).
    exports = subprocess.check_output(
        ["nm", "-D", "-S", "--defined-only", "--format=posix", "libpilot.so"],
        cwd=folder,
        text=True,
        timeout=30,
    )
    entries = [
        line.split()
        for line in exports.splitlines()
        if line.split()[:1] == ["transport"]
    ]
    if len(entries) != 1 or len(entries[0]) != 4 or entries[0][1] != "T":
        raise RuntimeError(f"Expected one sized transport export: {exports}")
    start, size = (int(field, 16) for field in entries[0][2:])
    if size <= 0:
        raise RuntimeError("Empty transport function")
    asm = subprocess.check_output(
        [
            "objdump",
            "-d",
            f"--start-address={start:#x}",
            f"--stop-address={start + size:#x}",
            "libpilot.so",
        ],
        cwd=folder,
        text=True,
        timeout=30,
    )
    moves = list(re.finditer(r"\bmovl?\s+%(edi|ecx),\s*%eax\b", asm))
    if len(moves) != 1:
        raise RuntimeError(f"Cannot identify the argument register: {asm}")
    return moves[0].group(1)


def convention_pair(broken: bool) -> Pair:
    """Spell out the native SysV convention or switch to Microsoft x64."""

    def provider(attr: str) -> Source:
        signature = f"{attr}int transport(int x)"
        return Source(
            signature + ";\n",
            '#include "api.h"\n' + signature + " { return x; }\n",
        )

    def witness(old: Path, new: Path) -> str:
        registers = (_argument_register(old), _argument_register(new))
        if registers != ("edi", "ecx" if broken else "edi"):
            raise RuntimeError(f"Unexpected transport argument registers {registers}")
        return f"transport argument register: {registers[0]} -> {registers[1]}"

    convention = "ms_abi" if broken else "sysv_abi"
    return Pair(
        provider(""),
        provider(f"__attribute__(({convention})) "),
        EntityClaim(
            EntityRef("transport", symbol="transport"),
            required=broken,
            kinds=frozenset({"CALLING_CONVENTION_CHANGED"}) if broken else frozenset(),
            needs=_L2,
            why="SysV passes the first int in EDI and Microsoft x64 in ECX.",
        ),
        witness,
    )
