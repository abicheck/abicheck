# SPDX-License-Identifier: Apache-2.0
"""Keep direct import visibility distinct from the stable executable symbol."""

from __future__ import annotations

import json
import shutil
import sys

import pytest

from abicheck.serialization import load_snapshot
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.module_exports import INITIALIZER, MODULE
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver
from formal.experiments.compiled_module import capture_interface, compile_interface
from formal.experiments.module_exports import ModuleForm, build, check_pair
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="uses ELF modules"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("clang", "clang++", "nm")),
        reason="requires Clang and binutils",
    ),
]


def test_module_export_survives_saved_compare(tmp_path):
    old, old_client = build(tmp_path / "old", (True, True, 0), "c++20", "clang++")
    new, new_client = build(tmp_path / "new", (False, True, 2), "c++20", "clang++")
    equivalent, _ = build(tmp_path / "equivalent", (True, True, 3), "c++20", "clang++")
    assert old_client == (True, True) and new_client == (False, True)

    def compare(before, after, *, depth="headers", contract="public"):
        output = tmp_path / "report.json"
        result = run(
            abicheck_command(
                "compare",
                before,
                after,
                "--depth",
                depth,
                "--contract",
                contract,
                "-o",
                f"json={output}",
            ),
            tmp_path,
            check=False,
        )
        assert output.is_file(), result.stderr
        report = json.loads(output.read_text())
        findings = [
            (
                c["kind"],
                c["symbol"],
                c["old_value"],
                c["new_value"],
                c.get("modulation_reason"),
            )
            for c in report["changes"]
            if c["symbol"] != INITIALIZER
        ]
        return result.returncode, report["verdict"], findings

    assert compare(old, new) == (
        2,
        "API_BREAK",
        [
            (
                "func_removed",
                "entry",
                "exported",
                "not exported",
                "declaration_removed_export_kept",
            )
        ],
    )
    assert compare(new, old, contract="all") == (
        0,
        "COMPATIBLE",
        [("func_added", "entry", "not exported", "exported", None)],
    )
    assert compare(old, equivalent) == (0, "NO_CHANGE", [])
    assert compare(old, new, depth="binary", contract="all") == (1, "UNCONFIRMED", [])

    snap = load_snapshot(old)
    assert {fn.name: fn.module_export for fn in snap.declarations.functions} == {
        "entry": (MODULE, True),
        "second": (MODULE, True),
    }
    for fn in snap.declarations.functions:
        fn.module_export = None
    legacy = tmp_path / "legacy.json"
    save_snapshot(snap, legacy)
    assert compare(legacy, new) == (0, "NO_CHANGE", [])


@pytest.mark.parametrize("spelling", [1, 2, 3], ids=["empty", "scoped", "macro"])
def test_attributed_primary_module_keeps_import_evidence(tmp_path, spelling):
    def release(path, state):
        return build(
            tmp_path / path, state, "c++20", "clang++", form=ModuleForm.ATTRIBUTED
        )

    old, before = release("old", (True, True, spelling))
    new, after = release("new", (False, True, spelling))
    plain, plain_client = release("plain", (True, True, 0))
    assert (before, after, plain_client) == ((True, True), (False, True), (True, True))
    expected = [
        ("exported_not_public", INITIALIZER, None, INITIALIZER, None),
        (
            "func_removed",
            "entry",
            "exported",
            "not exported",
            "declaration_removed_export_kept",
        ),
    ]
    assert check_pair(old, new, before, after) == {
        "verdict": "API_BREAK",
        "findings": expected,
    }
    assert check_pair(plain, old, plain_client, before) == {
        "verdict": "NO_CHANGE",
        "findings": expected[:1],
    }


def test_namespaced_module_records_qualified_import_visibility(tmp_path):
    def release(path, state):
        return build(
            tmp_path / path, state, "c++23", "clang++", form=ModuleForm.NAMESPACED
        )

    old, before = release("old", (True, True, 3))
    new, after = release("new", (False, True, 2))
    inner_export, equivalent = release("inner", (True, True, 0))
    assert (before, after, equivalent) == ((True, True), (False, True), (True, True))
    assert check_pair(old, inner_export, before, equivalent) == {
        "verdict": "NO_CHANGE",
        "findings": [("exported_not_public", INITIALIZER, None, INITIALIZER, None)],
    }
    assert check_pair(old, new, before, after) == {
        "verdict": "API_BREAK",
        "findings": [
            ("exported_not_public", INITIALIZER, None, INITIALIZER, None),
            (
                "func_removed",
                "entry",
                "exported",
                "not exported",
                "declaration_removed_export_kept",
            ),
        ],
    }


@pytest.mark.parametrize("form", [1, 2, 3], ids=["line", "sequence", "global-fragment"])
def test_line_directives_preserve_physical_module_export_evidence(tmp_path, form):
    standard = std_flag_for_driver("clang++", STANDARD_BY_NAME["c++26"])
    if standard is None:
        pytest.skip("requires a Clang C++26 mode")

    def release(label, state):
        return build(
            tmp_path / label,
            state,
            standard,
            "clang++",
            form=ModuleForm.LINE_DIRECTIVES,
        )

    old, before = release("old", (True, True, form))
    new, after = release("new", (False, True, form))
    plain, unchanged = release("plain", (True, True, 0))
    assert (before, after, unchanged) == ((True, True), (False, True), (True, True))
    assert check_pair(old, new, before, after) == {
        "verdict": "API_BREAK",
        "findings": [
            ("exported_not_public", INITIALIZER, None, INITIALIZER, None),
            (
                "func_removed",
                "entry",
                "exported",
                "not exported",
                "declaration_removed_export_kept",
            ),
        ],
    }
    assert check_pair(plain, old, unchanged, before) == {
        "verdict": "NO_CHANGE",
        "findings": [("exported_not_public", INITIALIZER, None, INITIALIZER, None)],
    }


def test_nested_using_export_leaves_direct_visibility_unknown(tmp_path):
    source = tmp_path / "facade.cppm"
    source.write_text(
        f"export module {MODULE};\n"
        'namespace west { extern "C" int entry() { return 3; } }\n'
        "export namespace proxy { using west::entry; }\n",
        encoding="utf-8",
    )
    flags = compile_interface(tmp_path, source, MODULE, "c++23", "clang++")
    library = tmp_path / "libprobe.so"
    run(["clang++", "-shared", "-s", "provider.o", "-o", library], tmp_path)
    run(
        ["clang++", *flags, "-pedantic-errors", "-x", "c++", "-fsyntax-only", "-"],
        tmp_path,
        f"import {MODULE};\nint use() {{ return proxy::entry(); }}\n",
    )
    snapshot = load_snapshot(capture_interface(tmp_path, source, library, "c++23"))
    assert {fn.mangled: fn.module_export for fn in snapshot.declarations.functions} == {
        "entry": None
    }
