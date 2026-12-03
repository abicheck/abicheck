"""Public binary comparisons retain member signatures and their qualified owners."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from abicheck.dwarf_metadata import parse_dwarf_metadata
from abicheck.serialization import load_snapshot
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.checkers.abicheck import snapshot
from abiforge.model import annotation_blocks, expansion_statements
from abiforge.model.reflected_member_pointers import DWARF_TYPES, PREAMBLE
from abiforge.run.single_factors import run
from formal.experiments.reflected_member_pointers import (
    ANNOTATIONS,
    COMPOSED_RETURNS,
    EXPANSION,
    INDIRECTIONS,
    NESTED_MEMBERS,
    REFLECTION,
    Witness,
    build,
    expected_changes,
)
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF libraries"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("g++", "nm")),
        reason="requires GCC and binutils",
    ),
]


def _compare(
    root: Path, old: Path, new: Path
) -> tuple[int, str, list[tuple[str, str, str, str]]]:
    report = root / "report.json"
    report.unlink(missing_ok=True)
    result = run(
        abicheck_command(
            "compare", old, new, "--depth", "binary", "-o", f"json={report}"
        ),
        root,
        check=False,
    )
    assert report.is_file(), result.stderr
    document = json.loads(report.read_text(encoding="utf-8"))
    findings = sorted(
        (c["kind"], c["symbol"], c["old_value"], c["new_value"])
        for c in document["changes"]
    )
    return result.returncode, document["verdict"], findings


@pytest.mark.parametrize("method", (False, True), ids=("data", "function"))
def test_dwarf_returns_preserve_member_pointer_types_and_owners(
    tmp_path: Path, method: bool
) -> None:
    preamble = expansion_statements.PREAMBLE if method else PREAMBLE
    dwarf_types = expansion_statements.DWARF_TYPES if method else DWARF_TYPES
    witness = EXPANSION if method else REFLECTION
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
            witness=witness,
        )[0]
        for release, state, header in (
            ("original", (0, 0, 0), direct),
            ("equivalent", (0, 0, 1), alias),
            ("changed", (1, 1, 1), changed),
        )
    )

    findings = expected_changes((0, 0), (1, 1), witness=witness)
    for name in ("snapshot.json", "libmembers.so"):
        old = original.parent / name
        assert _compare(tmp_path, old, equivalent.parent / name) == (0, "NO_CHANGE", [])
        assert _compare(tmp_path, equivalent.parent / name, old) == (0, "NO_CHANGE", [])
        assert _compare(tmp_path, old, updated.parent / name) == (
            4,
            "BREAKING",
            findings,
        )

    stale = load_snapshot(original)
    for fn in stale.declarations.functions:
        if fn.name in ("first", "second"):
            assert fn.return_type == dwarf_types[0][0]
            fn.return_type = "DW_TAG_ptr_to_member_type"
    legacy = tmp_path / "legacy.json"
    save_snapshot(stale, legacy)
    status, verdict, findings = _compare(tmp_path, legacy, updated)
    assert status == 0 and verdict in ("NO_CHANGE", "COMPATIBLE")
    assert {kind for kind, *_ in findings} <= {"public_surface_grew"}


@pytest.mark.parametrize("compiler", ("g++", "clang++"))
def test_member_function_signature_preserves_qualified_record_and_enum(
    tmp_path: Path, compiler: str
) -> None:
    if shutil.which(compiler) is None:
        pytest.skip(f"{compiler} unavailable")

    def source(side: str, *, alias: bool) -> str:
        direct = f"boxes::{side}"
        value, code = (
            ("Result", "Input") if alias else (f"{direct}::Value", f"{direct}::Code")
        )
        return (
            annotation_blocks.PREAMBLE
            + f"using Result = {direct}::Value; using Input = {direct}::Code;\n"
            f"auto first() -> {value} (boxes::Owner::*)() const {{ return &boxes::Owner::first_{side}; }}\n"
            f"auto second() -> int (boxes::Owner::*)(const {code} &) const {{ return &boxes::Owner::second_{side}; }}\n"
        )

    original, equivalent, updated = (
        build(
            tmp_path / release,
            compiler,
            "-std=c++20",
            (choice, choice, 0),
            source=source(side, alias=alias),
            witness=ANNOTATIONS,
        )[0]
        for choice, release, side, alias in (
            (0, "original", "left", False),
            (0, "equivalent", "left", True),
            (1, "changed", "right", True),
        )
    )
    findings = expected_changes((0, 0), (1, 1), witness=ANNOTATIONS)
    for name in ("snapshot.json", "libmembers.so"):
        old = original.parent / name
        assert _compare(tmp_path, old, equivalent.parent / name) == (0, "NO_CHANGE", [])
        assert _compare(tmp_path, old, updated.parent / name) == (
            4,
            "BREAKING",
            findings,
        )


@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.parametrize(
    "witness",
    (INDIRECTIONS, COMPOSED_RETURNS, NESTED_MEMBERS),
    ids=("indirect-parameter", "composed-return", "nested-members"),
)
def test_member_function_signature_preserves_scope_through_indirection(
    tmp_path: Path, compiler: str, witness: Witness
) -> None:
    if shutil.which(compiler) is None:
        pytest.skip(f"{compiler} unavailable")

    releases = {
        state: build(
            tmp_path / f"release-{i}",
            compiler,
            "-std=c++20",
            state,
            witness=witness,
        )[0].parent
        for i, state in enumerate(
            ((0, 0, 0), (0, 0, 1), (1, 0, 2), (0, 1, 3), (1, 1, 0))
        )
    }
    for name in ("snapshot.json", "libmembers.so"):
        old = releases[0, 0, 0] / name
        assert _compare(tmp_path, old, releases[0, 0, 1] / name) == (0, "NO_CHANGE", [])
        for new in ((1, 0, 2), (0, 1, 3), (1, 1, 0)):
            findings = expected_changes((0, 0), new[:2], witness=witness)
            assert _compare(tmp_path, old, releases[new] / name) == (
                4,
                "BREAKING",
                findings,
            )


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


@pytest.mark.parametrize("compiler", ("g++", "clang++"))
def test_repeated_member_owner_keeps_outer_const_on_its_own_pointer(
    tmp_path: Path, compiler: str
) -> None:
    if shutil.which(compiler) is None:
        pytest.skip(f"{compiler} unavailable")
    library = tmp_path / "libnested.so"
    expected = (
        "int (api::Owner::* (api::Owner::* const)(void) volatile &&)(int) const &"
    )
    run(
        [
            compiler,
            "-std=c++20",
            "-pedantic-errors",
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
        "namespace api { struct Owner {\n"
        "int inner(int n) const & { return n; }\n"
        "using Inner = int (Owner::*)(int) const &;\n"
        "Inner outer() volatile && { return &Owner::inner; }\n"
        "}; }\n"
        "using Pointer = decltype(&api::Owner::outer);\n"
        'extern "C" Pointer const exported;\n'
        'extern "C" Pointer const exported = &api::Owner::outer;\n'
        "struct Holder { Pointer const member; };\n"
        'extern "C" { Holder record{&api::Owner::outer}; }\n'
        f"static_assert(__is_same(decltype(exported), {expected}));\n",
    )
    saved = snapshot(
        library, [], version="1", is_cxx=True, backend="clang", gcc_options="-std=c++20"
    )
    variables = {v.name: v.type for v in saved.declarations.variables}
    assert variables["exported"] == expected
    layout = parse_dwarf_metadata(library).structs["Holder"]
    assert [(field.name, field.type_name) for field in layout.fields] == [
        ("member", expected)
    ]
