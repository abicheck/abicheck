"""Native C++ type equality and alias findings through the comparison workflow."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys

import pytest

from abicheck.checker import compare
from abicheck.model import AbiSnapshot
from abicheck.storage.snapshot_codec import decode_snapshot, save_snapshot
from abiforge.run.callable_aliases import ALIAS_FINDINGS, _build, replay
from abiforge.run.single_factors import inspect
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.parametrize(
    ("old", "new", "changed"),
    [
        ("int (*)(int) noexcept(0)", "int (*)(int)", False),
        ("int (Owner::*)(int) & noexcept(1)", "int (Owner::*)(int) & noexcept", False),
        ("int (*const)(int) noexcept(false)", "int (*)(int)", True),
        ("int (*)(int) noexcept(1)", "int (*)(int) noexcept(0)", True),
        (
            "int (*)(int) noexcept(sizeof(int) > 0)",
            "int (*)(int) noexcept(sizeof(int) == 0)",
            True,
        ),
        ("int (*)(int (*)() noexcept(1))", "int (*)(int (*)())", True),
    ],
)
def test_callable_aliases_from_legacy_snapshots(old, new, changed):
    before, after = (
        AbiSnapshot(
            library="libaliases.so", version="1", typedefs={"Callback": spelling}
        )
        for spelling in (old, new)
    )
    findings = compare(before, after).changes
    assert [
        (c.old_value, c.new_value)
        for c in findings
        if c.kind.name == "TYPEDEF_BASE_CHANGED"
    ] == ([(old, new)] if changed else [])


@pytest.mark.integration
@pytest.mark.parametrize("reduced", [False, True], ids=["reference", "lean"])
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_callable_alias_findings_follow_compiler_type_equality(
    tmp_path, reduced, backend
):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, GCC, Clang, nm and {backend}")
    report = replay(tmp_path, "g++", "c++17", reduced=reduced, backend=backend)
    assert report["scheduled_pairs_per_profile"] == (4 if reduced else 36)
    assert len(report["rows"]) == (34 if reduced else 226)
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]

    if reduced:
        return
    settings = ["--set", f"compile.frontend={backend}", "--set", "compile.std=c++17"]
    libraries = [tmp_path / side / "libaliases.so" for side in ("old", "new")]
    headers = [library.with_name("api.hpp") for library in libraries]
    frozen = []
    for library, header in zip(libraries, headers, strict=True):
        path = library.with_name("snapshot.json")
        save_snapshot(inspect(library, header, backend, ["-std=c++17"]), path)
        frozen.append(path)
    live = [
        *libraries,
        "-H",
        f"old={headers[0]}",
        "-H",
        f"new={headers[1]}",
        *settings,
    ]
    expected = {
        (row["alias"], kind.lower())
        for row in report["rows"]
        for kind in row["expected"]
    }
    kinds = (
        {kind.lower() for kind in ALIAS_FINDINGS}
        if backend == "clang"
        else {"typedef_base_changed"}
    )
    for inputs in (live, frozen):
        output = tmp_path / "report.json"
        proc = subprocess.run(
            abicheck_command("compare", *inputs, "-o", f"json={output}"),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 4, proc.stderr
        changes = json.loads(output.read_text())["changes"]
        assert {
            (c["symbol"], c["kind"]) for c in changes if c["kind"] in kinds
        } == expected


@pytest.mark.integration
def test_castxml_distinguishes_scoped_aliases_and_unobserved_suffixes(tmp_path):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", "castxml")
    ):
        pytest.skip("requires ELF, GCC, Clang, nm and CastXML")
    (tmp_path / "owners.hpp").write_text("", encoding="utf-8")
    flags = ["-std=c++17"]
    before, after = (
        inspect(
            *_build(
                tmp_path / side,
                "g++",
                flags[0],
                [
                    f"namespace east {{ using Callback = int (*)(int) {east}; }}",
                    f"namespace west {{ typedef int (*Callback)(int) {west}; }}",
                ],
            ),
            "castxml",
            flags,
        )
        for side, east, west in (
            ("old", "noexcept", "noexcept(false)"),
            ("new", "noexcept(0)", ""),
        )
    )
    matches = [
        c
        for c in compare(before, after).changes
        if c.kind.name == "TYPEDEF_BASE_CHANGED"
    ]
    assert len(matches) == 1
    change = matches[0]
    assert change.entity_id is not None
    assert change.entity_id.scope[0].name == "east"
    assert (change.old_value, change.new_value) == (
        "int (*)(int) noexcept",
        "int (*)(int)",
    )

    path = tmp_path / "baseline.json"
    save_snapshot(before, path)
    document = json.loads(path.read_text())
    rows = document["sections"]["semantic_ir"]["payload"]["semantic_ir"]["occurrences"]
    for row in rows:
        row["entity"].pop("callable_alias_suffix", None)
    legacy, _ = decode_snapshot(document)
    for old, new in ((legacy, after), (after, legacy)):
        assert not [
            c
            for c in compare(old, new).changes
            if c.kind.name == "TYPEDEF_BASE_CHANGED"
        ]


@pytest.mark.integration
def test_castxml_callable_member_aliases_follow_joint_lean_schedule(tmp_path):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm", "castxml")
    ):
        pytest.skip("requires ELF, GCC, Clang, nm and CastXML")
    report = replay(
        tmp_path,
        "g++",
        "c++17",
        reduced=True,
        backend="castxml",
        member_combinations=True,
    )
    assert (
        report["reference_pairs_per_profile"],
        report["scheduled_pairs_per_profile"],
    ) == (324, 36)
    assert len(report["rows"]) == 82
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]
