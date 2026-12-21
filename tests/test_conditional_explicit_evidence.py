# SPDX-License-Identifier: Apache-2.0
"""Dependent explicitness can change without an exported instantiation."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.compare.castxml_source_contracts import diff_castxml_source_contracts
from abicheck.dumper import dump
from abicheck.extract.headers.clang.conditional_explicit import (
    conditional_explicit_entries,
    public_conditional_explicit,
)
from abicheck.model import AbiSnapshot
from abicheck.serialization import load_snapshot, save_snapshot


@pytest.mark.integration
@pytest.mark.skipif(
    platform.system() != "Linux"
    or not all(shutil.which(tool) for tool in ("g++", "castxml", "clang++")),
    reason="Requires Linux, GCC C++20 and both header frontends",
)
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_uninstantiated_conversion(tmp_path: Path, backend: str) -> None:
    snapshots = {}
    for side, param, condition in (
        ("old", "T", "sizeof(T) > 4"),
        ("new", "T", "sizeof(T) > 2"),
        ("control", "Value", "sizeof(/* same */ Value)>4"),
    ):
        root = tmp_path / side
        root.mkdir()
        header = root / "api.hpp"
        header.write_text(
            f"namespace api {{ template<class {param}> struct Box {{ "
            f"explicit({condition}) Box({param}) {{}} }}; }}\n"
            'extern "C" int value();\n',
            encoding="utf-8",
        )
        compiler = ["g++", "-std=c++20", "-O2", "-g0", "-x", "c++"]
        lib = root / "libvalue.so"
        subprocess.run(
            [*compiler, "-s", "-shared", "-fPIC", "-", "-o", lib],
            input='#include "api.hpp"\nint value() { return 42; }',
            cwd=root,
            text=True,
            check=True,
            timeout=30,
        )
        client = subprocess.run(
            [*compiler, "-fsyntax-only", "-"],
            input='#include "api.hpp"\nint main() { api::Box<int> b = 1; }',
            cwd=root,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if side == "new":
            assert client.returncode != 0 and "Box<int>" in client.stderr
        else:
            assert client.returncode == 0, client.stderr
        snapshot = dump(lib, [header], header_backend=backend, gcc_options="-std=c++20")
        path = root / "snapshot.json"
        save_snapshot(snapshot, path)
        snapshots[side] = load_snapshot(path)

    result = compare(snapshots["old"], snapshots["new"])
    assert result.verdict == Verdict.COMPATIBLE_WITH_RISK
    changes = result.changes
    assert [(c.kind, c.symbol) for c in changes] == [
        (ChangeKind.CTOR_EXPLICIT_CONDITION_CHANGED, "api::Box::Box(type-param-0)")
    ]
    assert not compare(snapshots["old"], snapshots["control"]).changes


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("clang++") is None, reason="Requires Clang JSON AST")
def test_only_unambiguous_public_constructors(tmp_path: Path) -> None:
    header = tmp_path / "exposed.hpp"
    header.write_text(
        """
        #define CONVERSION explicit(sizeof(int) > 2)
        namespace api {
        struct Plain {
            CONVERSION Plain(short);
            explicit(alignof(long) >= 16) Plain(long);
            explicit(sizeof(int) == 1) Plain(int) = delete;
            explicit(false) Plain(float);
            private: explicit(sizeof(char) != 2) Plain(char);
        };
        template<class T> class Choice {
            public:
            explicit(sizeof(T) > 1) Choice(T) requires (sizeof(T) < 8);
            explicit(sizeof(T) > 2) Choice(T) requires (sizeof(T) >= 8);
            explicit(sizeof(T) > 3) Choice(T*);
        };
        template class Choice<int>;
        namespace { struct Local { explicit(sizeof(int) > 1) Local(int); }; }
        }
        """,
        encoding="utf-8",
    )
    ast = subprocess.run(
        ["clang++", "-std=c++20", "-Xclang", "-ast-dump=json", "-fsyntax-only", header],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    entries = conditional_explicit_entries(json.loads(ast.stdout))
    assert [(key, expression) for key, expression, _ in entries] == [
        ("api::Plain::Plain(long)", "explicit(alignof(long)>=16)"),
        ("api::Choice::Choice(type-param-0 *)", "explicit(sizeof(type-param-0)>3)"),
    ]
    assert public_conditional_explicit(entries, [("other.hpp",)], []) is None
    # An unavailable source range cannot stand in for a known expression.
    header.write_text("", encoding="utf-8")
    assert not conditional_explicit_entries(json.loads(ast.stdout))


def test_partial_table_never_substitutes_for_native_inventory() -> None:
    native = AbiSnapshot(
        library="libtest.so",
        version="1",
        castxml_source_contracts={
            "explicit Box::Box(int)": "explicit(sizeof(int) > 4)",
            "specialization size<int>": '["value", 4]',
        },
    )
    partial = AbiSnapshot(
        library="libtest.so",
        version="2",
        castxml_source_contracts={
            "clang:conditional-explicit-only": "1",
            "clang:explicit Box::Box(int)": "explicit(sizeof(int)>2)",
        },
    )
    assert not diff_castxml_source_contracts(native, partial)
    assert not diff_castxml_source_contracts(partial, native)
    mixed = AbiSnapshot(
        library="libtest.so",
        version="3",
        castxml_source_contracts={
            **(partial.castxml_source_contracts or {}),
            **(native.castxml_source_contracts or {}),
        },
    )
    assert not diff_castxml_source_contracts(mixed, partial)
    assert not diff_castxml_source_contracts(partial, mixed)
