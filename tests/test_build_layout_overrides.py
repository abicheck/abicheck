# SPDX-License-Identifier: Apache-2.0
"""Negative layout switches must reach both the header parse and evidence diff."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.build_context import _extract_flags
from abicheck.buildsource.adapters.compile_db import CompileDbAdapter
from abicheck.buildsource.build_diff import diff_build_evidence
from abicheck.buildsource.build_evidence import BuildEvidence, BuildOption
from abicheck.buildsource.compiler_record import extract_compiler_record


def _collect(root: Path, flags: list[str]) -> BuildEvidence:
    source = root / "unit.c"
    path = root / "compile_commands.json"
    path.write_text(
        json.dumps(
            [
                dict(
                    directory=str(root),
                    file=str(source),
                    arguments=["gcc", *flags, "-c", str(source)],
                )
            ]
        )
    )
    return CompileDbAdapter(path).collect()


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        (["-fshort-wchar", "-fno-short-wchar"], {}),
        (
            ["-fno-short-wchar", "-fshort-wchar"],
            {"wchar_model_changed": "-fshort-wchar"},
        ),
        (
            ["-fshort-wchar", "-fno-short-wchar", "-fshort-wchar"],
            {"wchar_model_changed": "-fshort-wchar"},
        ),
        (["-fpack-struct", "-fno-pack-struct"], {}),
        (["-fno-pack-struct", "-fpack-struct"], {"struct_packing_mode_changed": "1"}),
        (["-fpack-struct=2", "-fno-pack-struct"], {"struct_packing_mode_changed": "2"}),
        (["-fshort-enums", "-fno-short-enums"], {}),
    ],
)
def test_effective_modes_and_order(
    tmp_path: Path, flags: list[str], expected: dict[str, str]
) -> None:
    old = _collect(tmp_path, [])
    new = _collect(tmp_path, flags)
    assert _extract_flags(flags, tmp_path).extra_flags == flags
    assert new.compile_units[0].abi_relevant_flags == flags
    assert {
        c.kind.value: c.new_value for c in diff_build_evidence(old, new)
    } == expected


def test_legacy_wchar_option_does_not_drift(tmp_path: Path) -> None:
    current = _collect(tmp_path, ["-fshort-wchar"])
    legacy = BuildEvidence(
        build_options=[BuildOption("-fshort-wchar", "-fshort-wchar", abi_relevant=True)]
    )
    assert not diff_build_evidence(legacy, current)


@pytest.mark.integration
@pytest.mark.skipif(
    platform.system() != "Linux" or platform.machine() != "x86_64",
    reason="ELF SysV AMD64",
)
@pytest.mark.parametrize("cc", ["gcc", "clang"])
def test_recorded_switches_agree_with_object_sizes_without_debug(
    tmp_path: Path, cc: str
) -> None:
    if not shutil.which(cc):
        pytest.skip(f"requires {cc}")
    records = []
    for i, (flags, size, wide) in enumerate(
        [
            ([], 16, 4),
            (["-fshort-wchar"], 16, 2),
            (["-fshort-wchar", "-fno-short-wchar"], 16, 4),
            (["-fpack-struct", "-fno-pack-struct"], 16, 4),
            (["-fpack-struct=2", "-fno-pack-struct"], 10, 4),
        ]
    ):
        so = tmp_path / f"lib{i}.so"
        source = "struct Packet {char tag; long payload;}; struct Packet packet; __WCHAR_TYPE__ wide;"
        subprocess.run(
            [
                cc,
                "-O2",
                "-g0",
                "-s",
                "-shared",
                "-fPIC",
                "-frecord-gcc-switches",
                *flags,
                "-x",
                "c",
                "-",
                "-o",
                so,
            ],
            input=source,
            text=True,
            check=True,
            timeout=30,
        )
        symbols = subprocess.check_output(
            ["nm", "-D", "-S", "--defined-only", so], text=True, timeout=10
        )
        sizes = {
            row.split()[-1]: int(row.split()[1], 16) for row in symbols.splitlines()
        }
        assert (sizes["packet"], sizes["wide"]) == (size, wide)
        records.append(extract_compiler_record(so))
    assert [c.kind.value for c in diff_build_evidence(records[0], records[1])] == [
        "wchar_model_changed"
    ]
    assert not diff_build_evidence(records[0], records[2])
    assert not diff_build_evidence(records[0], records[3])
    assert [c.new_value for c in diff_build_evidence(records[0], records[4])] == ["2"]
