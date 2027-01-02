# SPDX-License-Identifier: Apache-2.0
"""Only an error drops a completion line, whichever compiler prints it."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.extract.headers.completion_rejections import rejected_driver_lines

_DECLARATIONS = """template <class T> struct Fwd;
template <class T> struct Bad { typename T::nope x; };
template <class T> struct Deep { Bad<T> b; };
template <unsigned long long N> struct Big { char c; };
[[deprecated]] int dep(int);
template <class T> struct Warns { int a[sizeof(dep(T{}))]; T x; };
template <class T> struct WarnsBad { int a[sizeof(dep(T{}))]; typename T::nope x; };
template <class T> struct Old { [[deprecated]] typedef T old; old x; };
"""
#: Each assertion and whether the class it names can be completed.
_ASKED = {
    "Big<18446744073709551615>": True,
    "Fwd<int>": False,
    "Old<int>": True,
    "Warns<int>": True,
    "WarnsBad<int>": False,
    "Warns<long>": True,
    "Bad<int>": False,
    "Deep<char>": False,
    "Big<3>": True,
}


@pytest.mark.integration
@pytest.mark.parametrize("colour", ["never", "always"])
@pytest.mark.parametrize("compiler", ["g++", "clang++"])
def test_each_class_is_judged_by_its_own_compilation(
    tmp_path: Path, compiler: str, colour: str
) -> None:
    """The oracle compiles every assertion alone and reads the exit code."""
    if not shutil.which(compiler):
        pytest.skip(f"needs {compiler}")
    (tmp_path / "api.h").write_text(_DECLARATIONS)
    driver = tmp_path / "driver.cpp"

    def run(names: list[str]) -> subprocess.CompletedProcess[str]:
        driver.write_text(
            '#include "api.h"\n'
            + "".join(f'static_assert(sizeof({n}) > 0, "");\n' for n in names)
        )
        return subprocess.run(
            [
                *(compiler, "-std=c++17", "-Wall", "-fsyntax-only"),
                *(f"-fdiagnostics-color={colour}", str(driver)),
            ],
            capture_output=True,
            text=True,
        )

    assert {n: run([n]).returncode == 0 for n in _ASKED} == _ASKED

    text = run(list(_ASKED)).stderr
    rejected = rejected_driver_lines(
        text, re.compile(re.escape(str(driver)) + r":(\d+):")
    )

    assert rejected == {i for i, ok in enumerate(_ASKED.values(), 2) if not ok}


_AT = re.compile(r"d\.hpp:(\d+):")


@pytest.mark.parametrize(
    ("text", "lines"),
    [
        ("d.hpp:7:1: warning: w\n", set()),
        ("d.hpp:7:1: error: e\n", {7}),
        ("d.hpp:7:1: fatal error: e\n", {7}),
        ("a.h:1:1: warning: w\nd.hpp:7:1: note: in instantiation of\n", set()),
        ("a.h:1:1: error: e\nd.hpp:7:1: note: in instantiation of\n", {7}),
        ("a.h:1:1: error: e\nd.hpp:7:1: warning: w\nd.hpp:8:1: note: n\n", set()),
        ("d.hpp:7:9:   required from here\na.h:1:1: error: e\n", {7}),
        ("d.hpp:7:9:   required from here\na.h:1:1: warning: w\n", set()),
        (
            "a.h:1:1: error: e\nd.hpp:7:9:   required from here\na.h:2:1: warning: w\n",
            set(),
        ),
        (
            "d.hpp:7:9:   required from here\na.h:1:1: note: n\nd.hpp:8:1: error: e\n",
            {8},
        ),
        (  # GCC prints the chain once, with the warning
            "d.hpp:7:9:   required from here\na.h:1:1: warning: w\na.h:2:1: error: e\n",
            {7},
        ),
        (  # clang does too, after it
            "a.h:1:1: warning: w\nd.hpp:7:1: note: in instantiation of\n"
            "a.h:2:1: error: e\n",
            {7},
        ),
        (
            "d.hpp:7:9:   required from here\na.h:1:1: warning: w\n"
            "d.hpp:8:9:   required from here\na.h:2:1: error: e\n",
            {8},
        ),
        (
            "a.h:1:1: warning: w\nd.hpp:7:1: note: in instantiation of\n"
            "a.h:2:1: error: e\nd.hpp:8:1: note: in instantiation of\n",
            {8},
        ),
        ("d.hpp:7:1: warning: w\na.h:1:1: error: e\n", set()),
        ("In file included from d.hpp:3:\na.h:1:1: error: e\n", set()),
    ],
)
def test_a_line_belongs_to_the_diagnostic_it_explains(
    text: str, lines: set[int]
) -> None:
    assert rejected_driver_lines(text, _AT) == lines
