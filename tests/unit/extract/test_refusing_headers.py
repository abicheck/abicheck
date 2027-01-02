# SPDX-License-Identifier: Apache-2.0
"""A header that opens with a failing ``static_assert`` is dropped unparsed."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.errors import SnapshotError
from abicheck.extract.refusing_headers import raise_if_refused, refusal
from abicheck.extract.unparseable_header_fallback import (
    attribute_failing_headers,
    parse_excluding_unparseable_headers,
)

REFUSING = {
    "first": 'static_assert(false, "no");\nint a;\n',
    "after_comments": '/* (c)\n *\n */\n// docs \\\nstill\n#pragma once\nstatic_assert(false, "no");\n',
    "no_message": "static_assert ( false );\n",
    "c_spelling": '_Static_assert(0, "no");\n',
    "byte_order_mark": '\ufeffstatic_assert(false, "no");\n',
}
PARSED = {
    "guarded": '#ifndef INSIDE\nstatic_assert(false, "no");\n#endif\n',
    "after_a_declaration": 'int a;\nstatic_assert(false, "no");\n',
    "commented_out": '/* static_assert(false, "no"); */ int a;\n',
    "line_comment": '// x \\\nstatic_assert(false, "no");\nint a;\n',
    "line_comment_then_blanks": '// C:\\docs\\ \t\nstatic_assert(false, "no");\nint a;\n',
    "on_the_pragma_line": '#pragma once static_assert(false, "no")\nint a;\n',
    "an_expression": 'static_assert(0 == 0, "ok");\nint a;\n',
    "holds": 'static_assert(true, "ok");\n',
    "error_directive": "#error no\n",
    "empty": "",
}


def _write(directory: Path, **texts: str) -> dict[str, Path]:
    paths = {name: directory / f"{name}.h" for name in texts}
    for name, path in paths.items():
        path.write_text(texts[name], encoding="utf-8")
    return paths


def test_exactly_the_headers_that_open_with_a_failing_assert_are_named(
    tmp_path: Path,
) -> None:
    paths = _write(tmp_path, **REFUSING, **PARSED)
    headers = list(paths.values())

    error = refusal(headers)

    assert error is not None
    assert attribute_failing_headers(error, headers) == [paths[n] for n in REFUSING]


@pytest.mark.skipif(not shutil.which("g++"), reason="needs g++")
@pytest.mark.integration
@pytest.mark.parametrize(
    "name", ["line_comment", "line_comment_then_blanks", "on_the_pragma_line"]
)
def test_the_compiler_accepts_what_looks_alike(tmp_path: Path, name: str) -> None:
    path = _write(tmp_path, **PARSED)[name]
    run = subprocess.run(
        ["g++", "-std=c++20", "-fsyntax-only", "-x", "c++", str(path)],
        capture_output=True,
    )
    assert run.returncode == 0


@pytest.mark.skipif(not shutil.which("g++"), reason="needs g++")
@pytest.mark.integration
@pytest.mark.parametrize("name", REFUSING)
def test_the_compiler_rejects_every_header_called_refusing(
    tmp_path: Path, name: str
) -> None:
    path = _write(tmp_path, **REFUSING)[name]
    run = subprocess.run(
        ["g++", "-std=c++20", "-fsyntax-only", "-x", "c++", str(path)],
        capture_output=True,
    )
    assert run.returncode != 0


def test_no_parse_is_spent_on_learning_it(tmp_path: Path) -> None:
    paths = _write(tmp_path, a="int a;", core=REFUSING["first"], b="int b;")
    parsed: list[list[Path]] = []

    def attempt(headers: list[Path]) -> str:
        parsed.append(headers)
        return "root"

    result = parse_excluding_unparseable_headers(list(paths.values()), attempt)

    assert result == ("root", [paths["core"]])
    assert parsed == [[paths["a"], paths["b"]]]


@pytest.mark.parametrize("names", [["first"], ["first", "no_message"], ["empty"]])
def test_the_parse_answers_when_all_or_none_refuse(
    tmp_path: Path, names: list[str]
) -> None:
    paths = _write(tmp_path, **REFUSING, **PARSED)
    missing = [] if "first" in names else [tmp_path / "missing.h"]
    assert refusal([*(paths[name] for name in names), *missing]) is None


def test_a_refusal_is_raised_as_a_failed_parse(tmp_path: Path) -> None:
    paths = _write(tmp_path, a="int a;", core=REFUSING["first"])
    with pytest.raises(SnapshotError, match="1 of 2 header"):
        raise_if_refused(paths.values())


@pytest.mark.parametrize(
    "text",
    [
        "#undef static_assert\n# define static_assert(...)\n",
        "#define/* */static_assert(...)\n",
        "#define /*" + "*//*" * 40 + "\n",
        "#define \\\n  _Static_assert(...)\n",
        "#define static_\\\nassert(...)\n",
        "#define false 1\n",
        "// what??/\n",
    ],
)
def test_a_header_that_changes_the_reading_leaves_it_to_the_parse(
    tmp_path: Path, text: str
) -> None:
    paths = _write(tmp_path, compat=text, core=REFUSING["first"], api="int a;")
    assert refusal(paths.values()) is None
