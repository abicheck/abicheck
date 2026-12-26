# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Real builds for three facts a report used to misname.

* A template specialization the headers only name through a pointer is completed
  from the template's definition. Where that is impossible (its argument is only
  declared) it stays incomplete, like a forward-declared struct: its layout is
  unmeasured, and it became opaque only if the template lost its definition.
* A member that moves between anonymous aggregates keeps its type.
* gold marks an unallocated common symbol by its section index alone.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from tests._real_builds import Pair, Tree, case, check, compare_pair

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="needs GCC and ELF"),
]

_CXX = "g++ -g -shared -fPIC a.cpp -o l.so"
_C = "gcc -g -shared -fPIC a.c -o l.so"


def _args(frontend: str) -> tuple[str, ...]:
    headers = ("-H", "old={old}/api.h", "-H", "new={new}/api.h")
    return (*headers, "--set", f"compile.frontend={frontend}")


def _cxx(template: str, *, args: str = "int", inline: str = "") -> Tree:
    header = f"{template}\nstruct H {{ W<{args}> *w; }};\nint g(H *);\n{inline}"
    source = '#include "api.h"\nint g(H *) { return 1; }\n'
    return Tree({"api.h": header, "a.cpp": source}, (_CXX,))


def _c(body: str) -> Tree:
    header = f"struct S {{ {body} }};\nint g(struct S *);\n"
    source = '#include "api.h"\nint g(struct S *s) { return 1; }\n'
    return Tree({"api.h": header, "a.c": source}, (_C,))


def _pair(old: Tree, new: Tree, frontend: str = "castxml") -> Pair:
    return Pair(old, new, args=_args(frontend), needs=("g++", "gcc", frontend))


def _kinds(pair: Pair, tmp_path: Path) -> set[str]:
    return {c["kind"] for c in compare_pair(pair, tmp_path)["changes"]}


_FIELD = ("template<class T> struct W { T t; char c; };", "int")
_BASE = (
    "struct B { int a; char b; };\ntemplate<class T> struct W : T { char c; };",
    "B",
)
_ARRAY = ("template<class T, int N> struct W { T t[N]; };", "int, 3")
_DECLARED = {"int": "class T", "B": "class T", "int, 3": "class T, int N"}
_SHAPES = [
    pytest.param(*shape, id=name)
    for name, shape in {"field": _FIELD, "base": _BASE, "array": _ARRAY}.items()
]


def _use(args: str) -> str:
    return f"inline unsigned long k(W<{args}> *p) {{ return sizeof(*p); }}\n"


_LAYOUT_KINDS = {
    "type_became_opaque",
    "type_field_added",
    "type_field_added_compatible",
    "type_field_removed",
    "type_base_changed",
    "type_size_changed",
    "ctor_overload_ambiguity_risk",
    "layout_unverifiable",
}


@pytest.mark.parametrize("measured_side", ["old", "new"])
@pytest.mark.parametrize(("template", "args"), _SHAPES)
def test_a_specialization_only_named_is_measured_from_its_definition(
    template: str, args: str, measured_side: str, tmp_path: Path
) -> None:
    measured = _cxx(template, args=args, inline=_use(args))
    named = _cxx(template, args=args)
    pair = (measured, named) if measured_side == "old" else (named, measured)
    assert not _kinds(_pair(*pair), tmp_path) & _LAYOUT_KINDS


@pytest.mark.parametrize(("template", "args"), _SHAPES)
def test_a_layout_change_is_seen_through_a_specialization_only_named(
    template: str, args: str, tmp_path: Path
) -> None:
    old = _cxx(template, args=args, inline=_use(args))
    new = _cxx(template.removesuffix("};") + "int extra; };", args=args)
    kinds = _kinds(_pair(old, new), tmp_path)
    assert "type_size_changed" in kinds
    assert "layout_unverifiable" not in kinds


def _argument(shape: str, *, complete: bool) -> Tree:
    """The template stays defined; its argument ``B`` may be only declared, so
    no compiler can instantiate the specialization."""
    template, args = _ON_ARGUMENT[shape]
    body = " { int a; char b; }" if complete else ""
    return _cxx(f"struct B{body};\n{template}", args=args)


_ON_ARGUMENT = {
    "field": (_FIELD[0], "B"),
    "base": ("template<class T> struct W : T { char c; };", "B"),
    "array": (_ARRAY[0], "B, 3"),
}


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("shape", _ON_ARGUMENT)
def test_a_specialization_neither_side_can_measure_is_no_finding(
    shape: str, frontend: str, tmp_path: Path
) -> None:
    """The new headers still define the template: no definition was hidden."""
    same = _argument(shape, complete=False)
    assert not _kinds(_pair(same, same, frontend), tmp_path)


@pytest.mark.parametrize("complete_side", ["old", "new"])
@pytest.mark.parametrize("shape", _ON_ARGUMENT)
def test_a_specialization_of_an_incomplete_argument_is_unmeasured_not_opaque(
    shape: str, complete_side: str, tmp_path: Path
) -> None:
    old = _argument(shape, complete=complete_side == "old")
    new = _argument(shape, complete=complete_side == "new")
    changes = compare_pair(_pair(old, new), tmp_path)["changes"]
    on_template = {c["kind"] for c in changes if c["symbol"].startswith("W<")}
    assert on_template & _LAYOUT_KINDS == {"layout_unverifiable"}


@pytest.mark.parametrize("inline", [True, False], ids=["measured", "named"])
@pytest.mark.parametrize(("template", "args"), _SHAPES)
def test_a_template_that_lost_its_definition_became_opaque(
    template: str, args: str, inline: bool, tmp_path: Path
) -> None:
    old = _cxx(template, args=args, inline=_use(args) if inline else "")
    base = template.split("\n")[0] + "\n" if args == "B" else ""
    new = _cxx(f"{base}template<{_DECLARED[args]}> struct W;", args=args)
    kinds = _kinds(_pair(old, new), tmp_path)
    assert "type_became_opaque" in kinds
    # The library may have changed the definition it no longer shows.
    assert "layout_unverifiable" in kinds


def test_specializations_named_on_both_sides_are_silent(tmp_path: Path) -> None:
    tree = _cxx(_FIELD[0])
    assert _kinds(_pair(tree, tree), tmp_path) == set()


_GROUPS = {
    "union-to-struct": (
        "int k; union { int a; int b; };",
        "int k; struct { int a; int b; };",
    ),
    "struct-to-union": (
        "int k; struct { int a; int b; };",
        "int k; union { int a; int b; };",
    ),
    "regrouped": (
        "union { int a; int b; }; union { int c; int d; };",
        "union { int a; int b; int c; }; int d;",
    ),
}


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize(("old", "new"), _GROUPS.values(), ids=_GROUPS)
def test_a_regrouped_member_does_not_change_its_type(
    old: str, new: str, frontend: str, tmp_path: Path
) -> None:
    kinds = _kinds(_pair(_c(old), _c(new), frontend), tmp_path)
    assert "anon_field_changed" in kinds
    assert "type_field_type_changed" not in kinds


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_a_retyped_anonymous_member_keeps_the_field_type_kind(
    frontend: str, tmp_path: Path
) -> None:
    old, new = "union { int a; float b; };", "union { int a; int b; };"
    kinds = _kinds(_pair(_c(old), _c(new), frontend), tmp_path)
    assert "type_field_type_changed" in kinds
    assert "anon_field_changed" not in kinds


def _common(declaration: str, link: str) -> Tree:
    source = f"{declaration}\nint f(int x) {{ return x; }}\n"
    return Tree({"a.c": source}, (f"gcc -g -shared -fPIC {link} a.c -o l.so",))


_GOLD = "-fcommon -fuse-ld=gold -Wl,--no-define-common"

CASES = [
    case(
        "layout_unverifiable",
        old=_argument("field", complete=True),
        new=_argument("field", complete=False),
        args=_args("castxml"),
        needs=("g++", "castxml"),
    ),
    case(
        "anon_field_changed",
        old=_c(_GROUPS["union-to-struct"][0]),
        new=_c(_GROUPS["union-to-struct"][1]),
        args=_args("castxml"),
        needs=("gcc", "castxml"),
    ),
    case(
        "common_symbol_risk",
        old=_common("int c = 1;", ""),
        new=_common("int c;", _GOLD),
        needs=("gcc", "ld.gold"),
    ),
]


@pytest.mark.parametrize(("kinds", "pair"), CASES)
def test_kind_from_a_real_build(
    kinds: tuple[str, ...], pair: Pair, tmp_path: Path
) -> None:
    check(compare_pair(pair, tmp_path), kinds)


@pytest.mark.parametrize("declaration", ["int c;", "double c;", "char c[64];"])
def test_gold_common_symbol_is_common_and_a_defined_one_is_not(
    declaration: str, tmp_path: Path
) -> None:
    from abicheck.elf_metadata import parse_elf_metadata
    from tests._real_builds import require

    require("gcc", "ld.gold")
    found = {}
    for name, link in (("common", _GOLD), ("defined", "-fno-common")):
        path = tmp_path / name
        path.mkdir()
        _common(declaration, link).build(path)
        symbols = {s.name: s for s in parse_elf_metadata(path / "l.so").symbols}
        found[name] = symbols["c"].sym_type.value
    assert found == {"common": "common", "defined": "object"}
