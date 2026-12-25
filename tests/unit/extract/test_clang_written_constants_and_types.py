# SPDX-License-Identifier: Apache-2.0
"""A template's constants, defaults and types as the compiler evaluates them.

Real clang ASTs of two spellings per case. The oracle for "the same" is a
``static_assert`` that the compiler accepts, or for "different", refuses.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from abicheck.extract.headers.clang.source_names import source_name_entries
from abicheck.extract.headers.clang.template_default_values import (
    bind_default_constants,
)
from abicheck.extract.headers.clang.written_types import resolved_text
from abicheck.model import source_name_table as keys

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("clang++") is None, reason="needs clang++"),
]

PREAMBLE = """
typedef int num; typedef int *ptr; enum E { e0, e1, e2 };
constexpr int two = 2;
template <class A, class B> struct eq { static constexpr bool v = false; };
template <class A> struct eq<A, A> { static constexpr bool v = true; };
"""

CONSTANTS = [
    ("int", "4", "2 * 2"),
    ("int", "4", "1 << 2"),
    ("int", "4", "two + 2"),
    ("int", "4", "5"),
    ("int", "2", "e2"),
    ("int", "1", "e2"),
    ("unsigned long long", "1ull << 40", "1099511627776ull"),
    ("unsigned long long", "1ull << 40", "1ull << 41"),
    ("bool", "true", "!false"),
    ("bool", "true", "1 > 2"),
    ("double", "0.5", "1.0 / 2"),
    ("double", "0.5", "0.25"),
]
TYPES = [
    ("int", "num"),
    ("int *", "num *"),
    ("int *", "ptr"),
    ("const int *", "const num *"),
    ("int *const", "const ptr"),
    ("const int *", "const ptr"),
    ("int *", "long *"),
    ("int", "E"),
]


def compiles(tmp_path: Path, source: str) -> bool:
    run = subprocess.run(
        ["clang++", "-std=c++17", "-fsyntax-only", "-xc++", "-"],
        input=PREAMBLE + source,
        text=True,
        capture_output=True,
        cwd=tmp_path,
    )
    return run.returncode == 0


def ast(tmp_path: Path, source: str) -> dict[str, Any]:
    header = tmp_path / "h.hpp"
    header.write_text(PREAMBLE + source)
    run = subprocess.run(
        ["clang++", "-std=c++17", "-fsyntax-only", "-Xclang", "-ast-dump=json", header],
        text=True,
        capture_output=True,
        check=True,
    )
    root: dict[str, Any] = json.loads(run.stdout)
    return root


@pytest.mark.parametrize(("kind", "old", "new"), CONSTANTS)
def test_a_constant_is_its_value(tmp_path: Path, kind: str, old: str, new: str) -> None:
    same = compiles(tmp_path, f"static_assert(({old}) == ({new}));")

    def row(value: str) -> str:
        text = (
            f"template <class T> struct K {{ static constexpr {kind} k = {value}; }};"
        )
        root = ast(tmp_path, text)
        bind_default_constants(root, {"two": 2})
        entries = {key: value for key, value, _ in source_name_entries(root)}
        return entries[keys.TEMPLATE_MEMBERS + "K"]

    assert (row(old) == row(new)) is same


@pytest.mark.parametrize(("old", "new"), TYPES)
def test_a_default_type_is_the_type_it_names(
    tmp_path: Path, old: str, new: str
) -> None:
    same = compiles(tmp_path, f"static_assert(eq<{old}, {new}>::v);")

    def named(default: str) -> str:
        root = ast(tmp_path, f"template <class T = {default}> struct K;")
        parameter = root["inner"][-1]["inner"][0]
        return resolved_text(parameter["defaultArg"]["type"], parameter)

    assert (named(old) == named(new)) is same
