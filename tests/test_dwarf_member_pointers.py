"""Public binary comparisons retain member signatures and their qualified owners."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from abicheck.serialization import load_snapshot
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.checkers.abicheck import snapshot
from abiforge.model import expansion_statements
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


@pytest.mark.parametrize("method", (False, True), ids=("data", "function"))
def test_dwarf_returns_preserve_member_pointer_types_and_owners(
    tmp_path: Path, method: bool
) -> None:
    preamble = expansion_statements.PREAMBLE if method else PREAMBLE
    dwarf_types = expansion_statements.DWARF_TYPES if method else DWARF_TYPES
    small, large = ("small", "large") if method else ("n", "m")

    def source(first_type: str, second_type: str, *, change: bool = False) -> str:
        first_member = large if change else small
        side = "right" if change else "left"
        return (
            preamble
            + f"auto first() -> {first_type} {{ return &boxes::left::Owner::{first_member}; }}\n"
            + f"auto second() -> {second_type} {{ return &boxes::{side}::Owner::{small}; }}\n"
        )

    direct = source(dwarf_types[0][0], dwarf_types[1][0])
    alias = source("boxes::Small", "boxes::Small")
    changed = source("boxes::Large", "boxes::Right", change=True)
    original, equivalent, updated = (
        build(
            tmp_path / release,
            "g++",
            "-std=c++20",
            state,
            source=header,
            expansion=method,
        )[0]
        for release, state, header in (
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

    findings = expected_changes((0, 0), (1, 1), expansion=method)
    for name in ("snapshot.json", "libmembers.so"):
        old = original.parent / name
        assert compare(old, equivalent.parent / name) == (0, "NO_CHANGE", [])
        assert compare(equivalent.parent / name, old) == (0, "NO_CHANGE", [])
        assert compare(old, updated.parent / name) == (4, "BREAKING", findings)

    stale = load_snapshot(original)
    for fn in stale.declarations.functions:
        if fn.name in ("first", "second"):
            assert fn.return_type == dwarf_types[0][0]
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


@pytest.mark.parametrize("compiler", ("g++", "clang++"))
def test_dwarf_member_function_retains_object_and_pointer_qualifiers(
    tmp_path: Path, compiler: str
) -> None:
    if shutil.which(compiler) is None:
        pytest.skip(f"{compiler} unavailable")
    library = tmp_path / "libmethods.so"
    run(
        [
            compiler,
            "-std=c++20",
            "-g",
            "-shared",
            "-fPIC",
            "-fvisibility-inlines-hidden",
            "-x",
            "c++",
            "-",
            "-o",
            library,
        ],
        tmp_path,
        "namespace api { struct Owner { int call(long x, ...) volatile && { return x; } }; }\n"
        "using Pointer = int (api::Owner::*)(long, ...) volatile &&;\n"
        'extern "C" Pointer const exported;\n'
        'extern "C" Pointer const exported = &api::Owner::call;\n',
    )
    saved = snapshot(
        library, [], version="1", is_cxx=True, backend="clang", gcc_options="-std=c++20"
    )
    param = "long int" if compiler == "g++" else "long"
    assert {v.name: v.type for v in saved.declarations.variables} == {
        "exported": f"int (api::Owner::* const)({param}, ...) volatile &&",
    }
