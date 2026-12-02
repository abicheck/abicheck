"""Regression coverage for authored inline coroutine bodies in source replay."""

from __future__ import annotations

import platform
import shutil

import pytest

from abicheck.buildsource.source_extractors.clang_nodes import _function_body
from abiforge.model.coroutine_bodies import COROUTINE_HEADERS, PUBLIC_FUNCTION, header
from formal.experiments.coroutine_bodies import (
    build_release,
    compare_source,
    measure_runtime,
)


def test_coroutine_fingerprint_reads_the_authored_statement():
    authored = {"kind": "CompoundStmt", "inner": [{"kind": "CoreturnStmt"}]}
    lowering = {"kind": "DeclStmt", "inner": [{"kind": "VarDecl", "name": "__promise"}]}
    wrapped = {"kind": "CoroutineBodyStmt", "inner": [authored, lowering]}
    assert _function_body({"inner": [wrapped]}) is authored


@pytest.mark.integration
def test_inline_coroutine_body_change_through_compare_cli(tmp_path):
    if platform.system() != "Linux" or any(
        shutil.which(tool) is None for tool in ("g++", "clang++", "clang", "nm")
    ):
        pytest.skip("requires Linux with GCC, Clang and nm")
    edit = next(
        edit for edit in COROUTINE_HEADERS if edit.grammar == "await-expression"
    )
    old, new, renamed = (tmp_path / name for name in ("old", "new", "renamed"))
    for path, declaration in (
        (old, edit.before),
        (new, edit.after),
        (renamed, header(edit.grammar, 1, rename=True)),
    ):
        build_release(path, edit, declaration, "c++20", "g++")
    assert [measure_runtime(path, 1) for path in (old, new, renamed)] == [1, 2, 1]
    changed = compare_source(old, new, tmp_path / "change.json", "c++20")
    assert changed["verdict"] == "COMPATIBLE_WITH_RISK"
    assert [(row["kind"], row["symbol"]) for row in changed["changes"]] == [
        ("inline_body_changed", PUBLIC_FUNCTION)
    ]
    control = compare_source(old, renamed, tmp_path / "rename.json", "c++20")
    assert not any(row["kind"] == "inline_body_changed" for row in control["changes"])
