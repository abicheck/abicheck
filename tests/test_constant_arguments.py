# SPDX-License-Identifier: Apache-2.0
"""A template pattern names the same type however its constants are written.

Bug class: a respelled constant read as another type. The values of the
exhaustive test are Python's; the compiled test asks the compiler which
spellings are one type.
"""

from __future__ import annotations

import itertools
import operator
import shutil
import subprocess

import pytest

from abicheck.extract.headers.clang.constant_arguments import with_constant_values

_BINARY = {
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
    "<<": operator.lshift,
    "|": operator.or_,
    "&": operator.and_,
    "^": operator.xor,
}
_PLACES = ("Arr<type-param-0, {}>", "type-param-0...[{}]", "A<B<{}>, C>", "int (&)[{}]")


@pytest.mark.parametrize("place", _PLACES)
def test_an_expression_of_literals_is_its_value(place: str) -> None:
    for a, b, c in itertools.product(range(4), repeat=3):
        for (one, first), (two, second) in itertools.product(_BINARY.items(), repeat=2):
            inner = first(a, b)
            if two == "<<" and inner < 0:
                continue
            text = place.format(f"({a} {one} {b}) {two} {c}")
            assert with_constant_values(text) == place.format(second(inner, c)), text


@pytest.mark.parametrize(
    "text",
    [
        "Arr<type-param-0, type-param-1 + 1>",
        "Arr<type-param-0, N + 1>",
        "Arr<type-param-0, sizeof(long)>",
        "Arr<type-param-0, sizeof(type-param-0)>",
        "Arr<type-param-0, sizeof(Named)>",
        "void (*)(type-param-0, int)",
        "A<true, false>",
        "A<1 / 0>",
        "A<'a'>",
        "A<type-param-0>[]",
        "bool (type-param-0) noexcept(1 + 1)",
    ],
)
def test_anything_else_keeps_its_text(text: str) -> None:
    assert with_constant_values(text) == text


@pytest.mark.integration
def test_the_compiler_agrees_which_spellings_are_one_type() -> None:
    if not shutil.which("g++"):
        pytest.skip("requires g++")
    spelled = ["3", "1 + 2", "(3)", "0x3", "3U", "1U + 2", "3L", "-3"]
    spelled += ["(6 > 5)", "true", "!0", "1", "(1 ? 3 : 4)", "~0 + 4", "2"]
    lines = ["#include <type_traits>", "template <auto N> struct A {};"]
    for a, b in itertools.product(spelled, repeat=2):
        same = with_constant_values(f"A<{a}>") == with_constant_values(f"A<{b}>")
        lines.append(
            f"static_assert(std::is_same_v<A<{a}>, A<{b}>> == {str(same).lower()});"
        )
    done = subprocess.run(
        ["g++", "-std=c++20", "-fsyntax-only", "-xc++", "-"],
        input="\n".join(lines),
        text=True,
        capture_output=True,
    )
    assert done.returncode == 0, done.stderr[:2000]


@pytest.mark.parametrize(
    ("written", "value"),
    [
        ("sizeof(int)", "4"),
        ("sizeof (unsigned long long)", "8"),
        ("sizeof(short) * 3", "6"),
        ("sizeof(int) == 4", "true"),
    ],
)
def test_a_size_every_target_shares_is_a_value(written: str, value: str) -> None:
    text = f"Arr<type-param-0, {written}>"
    assert with_constant_values(text) == f"Arr<type-param-0, {value}>"
