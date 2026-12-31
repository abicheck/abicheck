# SPDX-License-Identifier: Apache-2.0
"""One edit of a partial specialization is one finding, whatever its arguments.

Clang prints the arguments; the expected lists are written out from the C++
declarations, with the parameters named by position.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.compare.class_template_changes import _specialization
from abicheck.model import source_name_table as keys

_CASES = [
    ("class T, class... R", "N<T *, R...>", "type-param-0 *, type-param-1..."),
    ("int I", "N<int, A<int, I>>", "int, A<int, type-param-0>"),
    (
        "int I, int... J",
        "N<int, A<int, I>, A<int, J>...>",
        "int, A<int, type-param-0>, A<int, type-param-1>...",
    ),
    ("int... J", "V<1, J...>", "1, type-param-0..."),
    ("int J", "V<J, J>", "type-param-0, type-param-0"),
]


@pytest.mark.parametrize("prefix", ["non-type", "auto-non-type", "type", "value"])
def test_position_in_nested_template_argument(prefix: str) -> None:
    from abicheck.extract.headers.clang.template_rows import specialization_arguments

    arg = {
        "kind": "TemplateArgument",
        "type": {"qualType": f"A<int, {prefix}-parameter-0-1>"},
    }
    assert specialization_arguments({"inner": [arg]}, ()) == ["A<int, type-param-1>"]


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("clang++") is None, reason="requires clang++")
@pytest.mark.parametrize(("parameters", "name", "expected"), _CASES)
def test_only_an_expansion_is_spelled_as_one(
    tmp_path: Path, parameters: str, name: str, expected: str
) -> None:
    from abicheck.extract.headers.clang.concept_constraints import _type_param_names
    from abicheck.extract.headers.clang.template_rows import specialization_arguments

    source = tmp_path / "a.cpp"
    source.write_text(
        "template <class...> struct N {}; template <int...> struct V {};\n"
        "template <class, int> struct A {};\n"
        f"template <{parameters}> struct {name} {{}};\n",
        encoding="utf-8",
    )
    command = ["clang++", "-std=c++17", "-fsyntax-only", "-Xclang", "-ast-dump=json"]
    dump = subprocess.run([*command, str(source)], capture_output=True, check=True)
    (node,) = (
        child
        for child in json.loads(dump.stdout)["inner"]
        if child["kind"] == "ClassTemplatePartialSpecializationDecl"
    )
    levels = (_type_param_names(node["inner"]),)
    assert ", ".join(specialization_arguments(node, levels)) == expected


@pytest.mark.parametrize(
    ("pattern", "listed"),
    [
        ("Box<type-parameter-0-0>", "Box<type-param-0>"),
        ("Box<non-type-parameter-0-1>", "Box<type-param-1>"),
        ("Box<auto-non-type-parameter-0-1...>", "Box<type-param-1...>"),
        (
            "Box<int, std::is_same_v<type-parameter-0-0, int>>",
            "Box<int, is_same<type-param-0, int>::value>",
        ),
    ],
)
def test_two_spellings_of_a_specialization_are_one(pattern: str, listed: str) -> None:
    assert _specialization(f"n::{pattern}") == _specialization(f"n::{listed}")
    assert _specialization(f"n::{pattern}::size") == _specialization(f"n::{listed}")


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("Box<type-param-0, std::X>", "Box<type-param-0, X>"),
        ("n::std::Box<type-param-0>", "n::Box<type-param-0>"),
        ("Box<std::is_same<type-param-0, X>>", "Box<is_same<type-param-0, X>>"),
        (
            "Box<std::is_same_v<type-param-0, std::X>>",
            "Box<std::is_same_v<type-param-0, X>>",
        ),
        ("Box<n::std::is_void_v<X>>", "Box<n::is_void_v<X>>"),
        (
            "Box<std::is_same<type-param-0, X>::value_type>",
            "Box<is_same<type-param-0, X>::value_type>",
        ),
        ("Box<std::decay<X>::typeX>", "Box<decay<X>::typeX>"),
    ],
)
def test_a_namespace_that_tells_two_names_apart_stays(one: str, other: str) -> None:
    assert _specialization(one) != _specialization(other)


@pytest.mark.parametrize(
    "other",
    [
        "Box<type-parameter-1-0>",
        "Box<type-parameter-0-1>",
        "Box<template-parameter-0-0>",
        "Box<int>",
    ],
)
def test_another_specialization_stays_another(other: str) -> None:
    assert _specialization(other) != _specialization("Box<type-param-0>")
    assert keys.positional_parameters("my-type") == "my-type"
