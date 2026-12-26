"""``const`` inside the declarator of a pointer to a callable or an array.

A result ``int (*const *f())(int)`` in place of ``int (**f())(int)`` keeps the
register and rejects ``int (**p)(int) = f();``. The oracle is the compiler:
each pair is compiled with a client that keeps the result in a variable of the
old type.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.compare.callable_pointee_cv import (
    callable_pointer_levels,
    without_result_marker,
)
from tests.test_source_names_integration import build, compare

#: ``{p}`` is the function's name, with what the new release adds before it.
RESULTS = {
    "function": "int (*%s*{f}(int k))(int)",
    "function_twice": "int (**%s*{f}(int k))(char)",
    "member_function": "int (Has::*%s*{f}(int k))(int) const",
    "array": "%s int (*{f}(int k))[2]",
    "data_member": "int Has::*%s*{f}(int k)",
    "object": "int *%s*{f}(int k)",
}


@pytest.mark.parametrize("sigils", ["*%s*", "C::*%s*", "**%s*", "*%s**"])
@pytest.mark.parametrize("tail", ["(int)", "(int, char) const"])
@pytest.mark.parametrize("cv", ["const", "volatile"])
def test_the_level_of_a_qualifier_is_counted_from_the_callable(
    sigils: str, tail: str, cv: str
) -> None:
    old, new = (f"int ({sigils % text}){tail}" for text in ("", f"{cv} "))
    found = callable_pointer_levels(old, new)
    assert found is not None
    (was, depth), (now, _) = found
    level = sigils.split("%s")[0].count("*")
    assert (was, now) == (frozenset(), {(cv, level)})
    assert depth == sigils.count("*")


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # Another callable, another depth, and no callable at all.
        ("int (**)(int)", "int (*const *)(char)"),
        ("int (**)(int)", "long (*const *)(int)"),
        ("int (*)(int)", "int (*const *)(int)"),
        ("int **", "int *const *"),
    ],
)
def test_other_differences_are_not_qualifiers(old: str, new: str) -> None:
    assert callable_pointer_levels(old, new) is None


def test_the_value_itself_has_no_pointee_qualifier() -> None:
    found = callable_pointer_levels("int (*)(int)", "int (*const)(int)")
    assert found is not None and found[0] == found[1]


@pytest.mark.parametrize(
    ("spelling", "type_"),
    [
        ("int (*())(int)", "int (*)(int)"),
        ("int (*const *())[2]", "int (*const *)[2]"),
        ("int (C::*())(int) const", "int (C::*)(int) const"),
        # The empty list of a callback is its own.
        ("void (*)(int (*)())", "void (*)(int (*)())"),
        ("int (*)()", "int (*)()"),
    ],
)
def test_the_marker_of_a_result_is_no_part_of_the_type(
    spelling: str, type_: str
) -> None:
    assert without_result_marker(spelling) == type_


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures")
@pytest.mark.skipif(not shutil.which("g++"), reason="needs g++")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("result", RESULTS)
def test_a_result_that_rejects_its_old_client_is_a_source_break(
    tmp_path: Path, result: str, frontend: str
) -> None:
    pattern = RESULTS[result]
    variable = (pattern % "").replace("(int k)", "").replace("{f}", "kept")
    client = f'#include "api.h"\nvoid use() {{ {variable} = f(1); (void)kept; }}\n'
    accepted = []
    for side, qualifier in (("old", ""), ("new", "const ")):
        where = tmp_path / side
        where.mkdir()
        declared = (pattern % qualifier).replace("{f}", "f")
        (where / "api.h").write_text(
            f"#pragma once\nstruct Has {{ int v; int get(int) const; }};\n{declared};\n"
        )
        build(where, f"{declared} {{ return 0; }}")
        (where / "client.cpp").write_text(client)
        done = subprocess.run(
            ["g++", "-fsyntax-only", str(where / "client.cpp")], capture_output=True
        )
        accepted.append(done.returncode == 0)
    assert accepted == [True, False]
    assert "func_return_pointee_qualifier_added" in compare(tmp_path, frontend=frontend)
