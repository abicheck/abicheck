"""Native C++ type equality and alias findings through the comparison workflow."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys

import pytest

from abicheck.checker import compare
from abicheck.model import AbiSnapshot
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.run.callable_aliases import ALIAS_FINDINGS, replay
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
def test_callable_alias_findings_follow_compiler_type_equality(tmp_path, reduced):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "clang++", "nm")
    ):
        pytest.skip("requires ELF, GCC, Clang and nm")
    report = replay(tmp_path, "g++", "c++17", reduced=reduced)
    assert report["scheduled_pairs_per_profile"] == (4 if reduced else 36)
    assert len(report["rows"]) == (34 if reduced else 226)
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]

    if reduced:
        return
    settings = ["--set", "compile.frontend=clang", "--set", "compile.std=c++17"]
    libraries = [tmp_path / side / "libaliases.so" for side in ("old", "new")]
    headers = [library.with_name("api.hpp") for library in libraries]
    frozen = []
    for library, header in zip(libraries, headers, strict=True):
        path = library.with_name("snapshot.json")
        save_snapshot(inspect(library, header, "clang", ["-std=c++17"]), path)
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
    kinds = {kind.lower() for kind in ALIAS_FINDINGS}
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
