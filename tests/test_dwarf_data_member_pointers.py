"""Public binary comparisons retain the member type and the qualified owner."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from abicheck.serialization import load_snapshot
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.checkers.abicheck import snapshot
from abiforge.model.reflected_member_pointers import DWARF_TYPES, PREAMBLE
from abiforge.run.single_factors import run
from formal.experiments.reflected_member_pointers import build, expected_changes
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF libraries"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("g++", "nm")),
        reason="requires GCC and binutils",
    ),
]


def test_dwarf_returns_preserve_data_member_types_and_owners(tmp_path: Path) -> None:
    direct = PREAMBLE + (
        "auto first() -> int boxes::left::Owner::* { return &boxes::left::Owner::n; }\n"
        "auto second() -> int boxes::left::Owner::* { return &boxes::left::Owner::n; }\n"
    )
    alias = PREAMBLE + (
        "auto first() -> boxes::Small { return &boxes::left::Owner::n; }\n"
        "auto second() -> boxes::Small { return &boxes::left::Owner::n; }\n"
    )
    changed = PREAMBLE + (
        "auto first() -> boxes::Large { return &boxes::left::Owner::m; }\n"
        "auto second() -> boxes::Right { return &boxes::right::Owner::n; }\n"
    )
    original, equivalent, updated = (
        build(tmp_path / release, "g++", "-std=c++20", state, source=source)[0]
        for release, state, source in (
            ("original", (0, 0, 0), direct),
            ("equivalent", (0, 0, 1), alias),
            ("changed", (1, 1, 1), changed),
        )
    )

    def compare(
        old: Path, new: Path
    ) -> tuple[int, str, list[tuple[str, str, str, str]]]:
        report = tmp_path / "report.json"
        report.unlink(missing_ok=True)
        result = run(
            abicheck_command(
                "compare", old, new, "--depth", "binary", "-o", f"json={report}"
            ),
            tmp_path,
            check=False,
        )
        assert report.is_file(), result.stderr
        document = json.loads(report.read_text(encoding="utf-8"))
        findings = sorted(
            (c["kind"], c["symbol"], c["old_value"], c["new_value"])
            for c in document["changes"]
        )
        return result.returncode, document["verdict"], findings

    findings = expected_changes((0, 0), (1, 1))
    for name in ("snapshot.json", "libmembers.so"):
        old = original.parent / name
        assert compare(old, equivalent.parent / name) == (0, "NO_CHANGE", [])
        assert compare(equivalent.parent / name, old) == (0, "NO_CHANGE", [])
        assert compare(old, updated.parent / name) == (4, "BREAKING", findings)

    stale = load_snapshot(original)
    for fn in stale.declarations.functions:
        assert fn.return_type == DWARF_TYPES[0][0]
        fn.return_type = "DW_TAG_ptr_to_member_type"
    legacy = tmp_path / "legacy.json"
    save_snapshot(stale, legacy)
    status, verdict, findings = compare(legacy, updated)
    assert status == 0 and verdict in ("NO_CHANGE", "COMPATIBLE")
    assert {kind for kind, *_ in findings} <= {"public_surface_grew"}


def test_dwarf_data_member_array_keeps_outer_qualification(tmp_path: Path) -> None:
    library = tmp_path / "libarrays.so"
    run(
        [
            "g++",
            "-std=c++20",
            "-g",
            "-shared",
            "-fPIC",
            "-x",
            "c++",
            "-",
            "-o",
            library,
        ],
        tmp_path,
        "namespace api { struct Owner { int data[3]; }; }\n"
        "using Pointer = int (api::Owner::*)[3];\n"
        'extern "C" Pointer const exported;\n'
        'extern "C" Pointer const exported = &api::Owner::data;\n',
    )
    saved = snapshot(
        library, [], version="1", is_cxx=True, backend="clang", gcc_options="-std=c++20"
    )
    assert {v.name: v.type for v in saved.declarations.variables} == {
        "exported": "int (api::Owner::* const)[3]",
    }
