# SPDX-License-Identifier: Apache-2.0
"""What C bit-fields mean in a DSO, checked against their compiled DWARF facts.

The same generated caller passes an object representation by value to each
provider. It never interprets the field itself. The two windows of each width
touch opposite ends of an int, including a sign bit in position 31.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from elftools.elf.elffile import ELFFile

from abicheck.dwarf_metadata import parse_dwarf_metadata
from abicheck.model.abi_fundamental import FundamentalEncoding

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        (sys.platform, platform.machine(), sys.maxsize)
        != ("linux", "x86_64", 2**63 - 1),
        reason="Linux SysV AMD64 LP64",
    ),
]

_WINDOWS = [(width, shift) for width in range(1, 32) for shift in (0, 32 - width)]
_SIGNED = FundamentalEncoding.SIGNED
_UNSIGNED = FundamentalEncoding.UNSIGNED


def _record(width: int, shift: int, spelling: str) -> str:
    name = f"B{width}_{shift}"
    gap = f"unsigned int gap : {shift}; " if shift else ""
    return (
        f"struct {name} {{ {gap}{spelling} value : {width}; }};\n"
        f'_Static_assert(sizeof(struct {name}) == 4 && _Alignof(struct {name}) == 4, "{name}");'
    )


def _provider(spelling: str) -> str:
    # A volatile copy ensures the preserving plain -> signed control really
    # changes the implementation, even if the compiler gives both the same type.
    qualifier = "volatile " if spelling == "signed int" else ""
    lines = []
    for width, shift in _WINDOWS:
        name = f"B{width}_{shift}"
        lines.append(_record(width, shift, spelling))
        lines.append(
            f"long read_{name}(struct {name} x) "
            f"{{ {qualifier}long n = x.value; return n; }}"
        )
    return "\n".join(lines)


def _probes() -> list[tuple[str, int, int, int]]:
    """Name, carrier, signed value and unsigned value for each native call."""
    rows = []
    for width, shift in _WINDOWS:
        high = 1 << (width - 1)
        mask = 2 * high - 1
        outside = 0xFFFFFFFF ^ (mask << shift)
        # Width one has only two distinct payloads.
        for raw in sorted({0, high - 1, high, mask}):
            signed = raw - 2 * high if raw >= high else raw
            for fill in (0, outside):
                rows.append((f"B{width}_{shift}", (raw << shift) | fill, signed, raw))
    return rows


def _caller(probes: list[tuple[str, int, int, int]]) -> str:
    lines = ["#include <stdio.h>", "#include <string.h>"]
    for width, shift in _WINDOWS:
        name = f"B{width}_{shift}"
        lines.append(_record(width, shift, "signed int"))
        lines.append(f"long read_{name}(struct {name});")
    lines.append("int main(void) {")
    for name, word, _, _ in probes:
        lines.append(
            f"{{ struct {name} x; unsigned int bits = {word}U; "
            f'memcpy(&x, &bits, sizeof(x)); printf("%ld\\n", read_{name}(x)); }}'
        )
    return "\n".join([*lines, "return 0; }"])


def _check_dwarf(library: Path, expected: FundamentalEncoding) -> None:
    records = parse_dwarf_metadata(library).structs
    for width, shift in _WINDOWS:
        record = records[f"B{width}_{shift}"]
        assert record.byte_size == 4
        (field,) = (f for f in record.fields if f.name == "value")
        assert field.byte_offset is not None
        assert (field.byte_offset * 8 + field.bit_offset, field.bit_size) == (
            shift,
            width,
        )
        fact = field.type_abi_fact
        assert fact is not None, (library, record.name)
        assert (fact.encoding, fact.size) == (expected, 4), (library, record.name)


def _text(path: Path) -> bytes:
    with path.open("rb") as stream:
        section = ELFFile(stream).get_section_by_name(".text")
        assert section is not None
        return bytes(section.data())


@pytest.mark.parametrize("compiler", ["gcc", "clang"])
def test_sysv_bit_sign_native(tmp_path: Path, compiler: str) -> None:
    if not shutil.which(compiler):
        pytest.skip(f"requires {compiler}")
    # Clang does not support GCC's -funsigned-bitfields.
    builds: list[tuple[str, str, FundamentalEncoding, list[str]]] = [
        ("plain", "int", _SIGNED, []),
        ("signed", "signed int", _SIGNED, []),
        ("unsigned", "unsigned int", _UNSIGNED, []),
    ]
    if compiler == "gcc":
        builds.append(("flag", "int", _UNSIGNED, ["-funsigned-bitfields"]))
    probes = _probes()
    assert len(probes) == 488
    binary = tmp_path / "caller"
    results = {}
    for variant, spelling, expected, flags in builds:
        root = tmp_path / variant
        root.mkdir()
        library = root / "libfields.so"
        subprocess.run(
            [
                compiler,
                "-std=c17",
                "-O2",
                "-gdwarf-5",
                "-shared",
                "-fPIC",
                *flags,
                "-x",
                "c",
                "-",
                "-o",
                library,
            ],
            input=_provider(spelling),
            text=True,
            check=True,
            timeout=45,
        )
        _check_dwarf(library, expected)
        if variant == "plain":
            subprocess.run(
                [
                    compiler,
                    "-std=c17",
                    "-O2",
                    "-x",
                    "c",
                    "-",
                    f"-L{root}",
                    "-lfields",
                    "-o",
                    binary,
                ],
                input=_caller(probes),
                text=True,
                check=True,
                timeout=45,
            )
        run = subprocess.run(
            [binary],
            check=True,
            text=True,
            capture_output=True,
            timeout=10,
            env={**os.environ, "LD_LIBRARY_PATH": str(root)},
        )
        values = list(map(int, run.stdout.splitlines()))
        for (name, word, signed, unsigned), actual in zip(probes, values, strict=True):
            assert actual == (signed if expected == _SIGNED else unsigned), (
                variant,
                name,
                hex(word),
                actual,
            )
        results[variant] = values
    assert results["plain"] == results["signed"]
    assert _text(tmp_path / "plain/libfields.so") != _text(
        tmp_path / "signed/libfields.so"
    )
    if compiler == "gcc":
        assert results["flag"] == results["unsigned"]
    # Each window has preserved and changed interpretations at equal offsets.
    for changes in (False, True):
        assert {
            name
            for (name, *_), old, new in zip(
                probes, results["signed"], results["unsigned"], strict=True
            )
            if (old != new) == changes
        } == {f"B{w}_{s}" for w, s in _WINDOWS}
