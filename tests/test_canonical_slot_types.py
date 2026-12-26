# SPDX-License-Identifier: Apache-2.0
"""A slot that is only written in another way did not change its type.

The compiler is the oracle: ``static_assert`` of ``std::is_same`` proves each
pair of spellings to be one type, or two. Then the same pair is written in each
slot that no mangled name encodes. abicheck must report nothing for one type,
and must report each slot for two types.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.compare.canonical_slot_types import drop_canonical_respellings
from abicheck.model import AbiSnapshot, Function, Param, Variable, Visibility
from abicheck.model.abi_fundamental import AbiFundamental, FundamentalEncoding
from abicheck.model.canonical_type_spelling import builtin_canonical_spelling
from abicheck.model.change import Change
from abicheck.model.change_catalog.assembled import COMPATIBLE_KINDS
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.fact import Fact
from abicheck.model.source_name_table import CANONICAL_TYPE
from abicheck.serialization import load_snapshot, save_snapshot
from abicheck.workflows.dump.native import run_dump

_LINUX_ONLY = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="builds an ELF library with g++"
)

_PRELUDE = """
struct A { int a; }; struct B { int b; int c; };
enum class mode { read, write = 4, both }; enum flat { f0, f1 = 7 };
namespace lib { inline namespace v1 {
  template <class T> struct Alloc { T *p; };
  template <class T, int N = 1, class R = Alloc<T>> struct Box {
    T v[N]; R r; typedef T value_type; typedef Box<T, N + 1> next; };
  template <class T, mode M = mode::write> struct Acc { T *p; Acc(); Acc(int); };
  template <class T, bool F = true, unsigned U = 4000000000u> struct Flag { T t; };
  template <class T, T V> struct Constant { static T value; };
  using yes = Constant<bool, true>;
  template <class T, T V = T(-1)> struct Limit { T *p; };
  template <class... T> struct Tup { int n; };
  template <class T> struct Trait { typedef Box<T, 4> type; };
  template <class T> using trait_t = typename Trait<T>::type;
  template <class T> using ptr_t = T *;
  const int kDefault = 3;
  template <class T, int N = kDefault> struct Const { T v[N]; };
  using float4 = Box<float, 4>;
  struct Holder { typedef Box<float> type; struct Inner { int i; }; };
  struct Derived : Holder { int d; };
} }
namespace low { using lib::Box; using namespace lib; }
namespace alias = lib;
/* Both sides name these first, and in one way. */
struct Keep { lib::Trait<int> trait; lib::Acc<int> acc; lib::Holder holder; };
"""

#: Two spellings of one class type.
_SAME = {
    "default_value": ("lib::Box<float>", "lib::Box<float, 1>"),
    "dependent_default": (
        "lib::Box<float, 1>",
        "lib::Box<float, 1, lib::Alloc<float>>",
    ),
    "inline_namespace": ("lib::Box<int>", "lib::v1::Box<int, 1, lib::v1::Alloc<int>>"),
    "scoped_alias": ("lib::float4", "lib::Box<float, 4>"),
    "member_typedef": ("lib::Holder::type", "lib::Box<float>"),
    "inherited_typedef": ("lib::Derived::type", "lib::Holder::type"),
    "inherited_class": ("lib::Derived::Inner", "lib::Holder::Inner"),
    "alias_template": ("lib::trait_t<int>", "lib::Box<int, 4>"),
    "scoped_enumerator": ("lib::Acc<int>", "lib::Acc<int, mode::write>"),
    "cast_enumerator": ("lib::Acc<int, (mode)5>", "lib::Acc<int, mode::both>"),
    "wide_unsigned": ("lib::Flag<int>", "lib::Flag<int, true, 4000000000u>"),
    "dependent_bool": ("lib::yes", "lib::Constant<bool, true>"),
    "dependent_value": (
        "lib::Limit<unsigned short>",
        "lib::Limit<unsigned short, 65535>",
    ),
    "pack": ("lib::Tup<A, lib::Box<B>>", "lib::Tup<A, lib::Box<B, 1>>"),
    "constant_default": ("lib::Const<A>", "lib::Const<A, 3>"),
    "using_declaration": ("low::Box<A>", "lib::Box<A, 1>"),
    "using_directive": ("low::Tup<A, B>", "lib::Tup<A, B>"),
    "namespace_alias": ("alias::Tup<B>", "lib::Tup<B>"),
    "global_scope": ("A", "::A"),
    "pointer_argument": ("lib::Alloc<const A *>", "lib::Alloc<lib::ptr_t<const A>>"),
    "cv_order": ("lib::Alloc<A const>", "lib::Alloc<const A>"),
    "function_argument": (
        "lib::Tup<void (*)(lib::Box<A>, int)>",
        "lib::Tup<void (*)(lib::Box<A, 1>, signed)>",
    ),
}
#: Two spellings of two class types.
_DIFFERENT = {
    "other_value": ("lib::Box<float>", "lib::Box<float, 2>"),
    "other_default": ("lib::Box<float>", "lib::Box<float, 1, lib::Alloc<int>>"),
    "other_enumerator": ("lib::Acc<int>", "lib::Acc<int, mode::read>"),
    "other_dependent": ("lib::yes", "lib::Constant<bool, false>"),
    "other_width": ("lib::Limit<unsigned short>", "lib::Limit<unsigned>"),
    "other_bool": ("lib::Flag<int>", "lib::Flag<int, false>"),
    "other_target": ("lib::float4", "lib::Box<float>"),
    "other_member": ("lib::Holder::type", "lib::Holder::type::next"),
    "other_constness": ("lib::Alloc<const A *>", "lib::Alloc<A *>"),
    "pack_order": ("lib::Tup<A, B>", "lib::Tup<B, A>"),
}
_TAKE = "void take(S *);"
_TAKEN = "void take(S *) {{}}"
#: ``slot -> (declarations, definitions)``, each in its own namespace. ``{t}`` is
#: the type.
_SLOTS = {
    "result": (
        "{t} make(); {t} *find(); struct S {{ {t} member(); static {t} s(); }};",
        "{t} make() {{ throw 0; }} {t} *find() {{ return 0; }} "
        "{t} S::member() {{ throw 0; }} {t} S::s() {{ throw 0; }}",
    ),
    "field": ("struct S {{ {t} slot; int tail; }}; " + _TAKE, _TAKEN),
    "bases": ("struct S : {t} {{ int tail; }}; " + _TAKE, _TAKEN),
    "variable": ("extern {t} *slot, *many[2];", "{t} *slot, *many[2];"),
    "union": ("union S {{ {t} *slot; int tail; }}; " + _TAKE, _TAKEN),
    "typedef": ("typedef {t} Slot; void take(Slot *);", "void take(Slot *) {{}}"),
    "constructor": ("struct S {{ S({t} const &); int a; }};", "S::S({t} const &) {{}}"),
    "overloads": (
        "struct S {{ S({t} const &); S({t} *, int = 1); S(int); int a; }};",
        "S::S({t} const &) {{}} S::S({t} *, int) {{}} S::S(int) {{}}",
    ),
    "parameter": (
        "void take({t} const &, {t} *, int); struct S {{ void member({t} *); }};",
        "void take({t} const &, {t} *, int) {{}} void S::member({t} *) {{}}",
    ),
    "linkage": (
        'extern "C" {t} *c_{n}({t} *, int);',
        "{t} *c_{n}({t} *, int) {{ return 0; }}",
    ),
}


def _texts(cases: dict[str, tuple[str, str]], side: int) -> tuple[str, str]:
    """The header, and the definitions of what it declares."""
    texts = []
    for part in (0, 1):
        rows = [
            f"namespace {name}_{slot}_cell {{ "
            + slot_texts[part].format(t=spellings[side], n=f"{name}_{slot}_cell")
            + " }"
            for name, spellings in cases.items()
            for slot, slot_texts in _SLOTS.items()
        ]
        texts.append("\n".join(rows) + "\n")
    return "#pragma once\n" + _PRELUDE + texts[0], texts[1]


def _library(directory: Path, header: str, body: str = "") -> tuple[Path, Path]:
    directory.mkdir(parents=True)
    path = directory / "api.h"
    path.write_text(header)
    (directory / "lib.cpp").write_text(
        f'#include "api.h"\n#include <type_traits>\n{body}\nint anchor;\n'
    )
    library = directory / "lib.so"
    command = ["g++", "-std=c++17", "-w", "-shared", "-fPIC", "-o", str(library)]
    subprocess.run([*command, str(directory / "lib.cpp")], check=True)
    return library, path


def _snapshot(
    built: tuple[Path, Path], frontend: str, stored: Path | None = None
) -> AbiSnapshot:
    library, header = built
    snapshot = run_dump(
        library, "elf", headers=[header], version="v", frontend=frontend, lang="c++"
    )
    if stored is None:
        return snapshot
    save_snapshot(snapshot, stored)
    return load_snapshot(stored)


def _reported(old: AbiSnapshot, new: AbiSnapshot) -> dict[str, set[str]]:
    """The findings above COMPATIBLE, by the cell that they name."""
    found = defaultdict(set)
    for change in compare(old, new).changes:
        if change.kind in COMPATIBLE_KINDS:
            continue
        text = f"{change.symbol} {change.qualified_name} {change.entity_id}"
        text = text.replace("__abicheck_ctor__", "")
        # A mangled name has the length of the namespace before its name.
        cells = set(re.findall(r"([a-z_]+_cell)", re.sub(r"\d+", " ", text)))
        for cell in cells or {f"? {change.kind} {text}"}:
            found[cell.removeprefix("c_")].add(change.kind.name)
    return dict(found)


def _assert_oracle(tmp_path: Path) -> None:
    lines = [
        f"static_assert({sign}std::is_same<{a}, {b}>::value, {name!r});".replace(
            "'", '"'
        )
        for sign, cases in (("", _SAME), ("!", _DIFFERENT))
        for name, (a, b) in cases.items()
    ]
    _library(tmp_path / "oracle", "#pragma once\n" + _PRELUDE, "\n".join(lines))


def _pair(tmp_path: Path, cases: dict[str, tuple[str, str]]) -> list[tuple[Path, Path]]:
    return [_library(tmp_path / str(side), *_texts(cases, side)) for side in (0, 1)]


def _need(frontend: str) -> None:
    for tool in ("g++", "clang", frontend):
        if shutil.which(tool) is None:
            pytest.skip(f"{tool} is not installed")


@_LINUX_ONLY
@pytest.mark.integration
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_one_type_in_two_spellings_is_no_change(tmp_path: Path, frontend: str) -> None:
    _need(frontend)
    _assert_oracle(tmp_path)
    old, new = _pair(tmp_path, _SAME)
    live = _snapshot(old, frontend), _snapshot(new, frontend)
    assert _reported(*live) == {}
    assert _reported(*reversed(live)) == {}
    stored = _snapshot(old, frontend, tmp_path / "old.json")
    assert _reported(stored, live[1]) == {}
    # The recorded types answer: without them the spellings are compared.
    bare = [
        replace(snapshot, cxx_source_names=None, resolved_slot_types=None)
        for snapshot in live
    ]
    assert len(_reported(*bare)) > len(_SAME)
    assert len(_reported(bare[0], live[1])) > len(_SAME)


@_LINUX_ONLY
@pytest.mark.integration
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_two_types_are_reported_in_every_slot(tmp_path: Path, frontend: str) -> None:
    _need(frontend)
    old, new = _pair(tmp_path, _DIFFERENT)
    expected = {f"{name}_{slot}_cell" for name in _DIFFERENT for slot in _SLOTS}
    live = _snapshot(old, frontend), _snapshot(new, frontend)
    assert expected - set(_reported(*live)) == set()
    stored = _snapshot(old, frontend, tmp_path / "old.json")
    assert expected - set(_reported(stored, live[1])) == set()


#: ``(old, new)`` declarations and definitions that a wrong lookup or a lost
#: property would call the same type.
_TRAPS = {
    # The nearer declaration of the name is another type.
    "shadowed": (
        (
            "typedef lib::Box<A> T; struct S { lib::Box<A> *member(); };",
            "lib::Box<A> *S::member() { return 0; }",
        ),
        (
            "typedef lib::Box<A> T; struct S { typedef lib::Box<B> T; T *member(); };",
            "lib::Box<B> *S::member() { return 0; }",
        ),
    ),
    "retargeted_alias": (
        ("typedef A *H; A *make();", "A *make() { return 0; }"),
        ("typedef B *H; H make();", "H make() { return 0; }"),
    ),
    "aligned_alias": (
        (
            "typedef A H __attribute__((aligned(16))); struct S { char c; A f; }; "
            "void take(S *);",
            "void take(S *) {}",
        ),
        (
            "typedef A H __attribute__((aligned(16))); struct S { char c; H f; }; "
            "void take(S *);",
            "void take(S *) {}",
        ),
    ),
    "aligned_result": (
        (
            "typedef A H __attribute__((aligned(16))); A *make();",
            "A *make() { return 0; }",
        ),
        (
            "typedef A H __attribute__((aligned(16))); H *make();",
            "H *make() { return 0; }",
        ),
    ),
    "moved_default": (
        (
            "template <class T, int N = 1> struct D { T v[N]; }; D<int, 1> *make();",
            "D<int, 1> *make() { return 0; }",
        ),
        (
            "template <class T, int N = 2> struct D { T v[N]; }; D<int> *make();",
            "D<int> *make() { return 0; }",
        ),
    ),
    "constructor_deleted": (
        (
            "struct S { S(lib::Box<A> const &); int a; };",
            "S::S(lib::Box<A> const &) {}",
        ),
        ("struct S { S(lib::Box<A, 1> const &) = delete; int a; };", ""),
    ),
    "base_became_virtual": (
        ("struct S : lib::Box<A> { int a; }; void take(S *);", "void take(S *) {}"),
        (
            "struct S : virtual lib::Box<A, 1> { int a; }; void take(S *);",
            "void take(S *) {}",
        ),
    ),
    # Every slot keeps its type; a caller's values reach other parameters.
    "reordered": (
        ("void f(A *, int left, int right);", "void f(A *, int, int) {}"),
        ("void f(A *, int right, int left);", "void f(A *, int, int) {}"),
    ),
    "reordered_and_respelled": (
        (
            "void f(lib::Box<A> *b, int left, int mid, int right);",
            "void f(lib::Box<A> *, int, int, int) {}",
        ),
        (
            "void f(lib::Box<A, 1> *b, int mid, int right, int left);",
            "void f(lib::Box<A> *, int, int, int) {}",
        ),
    ),
    "reordered_and_respelled_constructor": (
        (
            "struct S { S(lib::Box<A> *b, int left, int right); };",
            "S::S(lib::Box<A> *, int, int) {}",
        ),
        (
            "typedef lib::Box<A> T; struct S { S(T *b, int right, int left); };",
            "S::S(lib::Box<A> *, int, int) {}",
        ),
    ),
    "respelled_and_widened_constructor": (
        ("struct S { S(lib::Box<A> *b, int v); };", "S::S(lib::Box<A> *, int) {}"),
        (
            "typedef lib::Box<A> T; struct S { S(T *b, long v); };",
            "S::S(lib::Box<A> *, long) {}",
        ),
    ),
    "condition_of_noexcept": (
        (
            "constexpr bool safe = true; using F = void (*)(int) noexcept(safe); "
            "using G = F; struct S { G f; }; void take(S *);",
            "void take(S *) {}",
        ),
        (
            "constexpr bool safe = false; using F = void (*)(int) noexcept(safe); "
            "using G = F; struct S { G f; }; void take(S *);",
            "void take(S *) {}",
        ),
    ),
}


@_LINUX_ONLY
@pytest.mark.integration
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_a_real_change_next_to_a_respelling_is_kept(
    tmp_path: Path, frontend: str
) -> None:
    _need(frontend)
    built = [
        _library(
            tmp_path / str(side),
            "#pragma once\n"
            + _PRELUDE
            + "\n".join(
                f"namespace {name}_cell {{ {sides[side][0]} }}"
                for name, sides in _TRAPS.items()
            ),
            "\n".join(
                f"namespace {name}_cell {{ {sides[side][1]} }}"
                for name, sides in _TRAPS.items()
            ),
        )
        for side in (0, 1)
    ]
    rows = _reported(*(_snapshot(b, frontend) for b in built))
    assert {f"{name}_cell" for name in _TRAPS} - set(rows) == set()


@_LINUX_ONLY
@pytest.mark.integration
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("keywords", ["void *", "unsigned long", "int const *"])
def test_a_type_written_with_keywords_alone_equals_its_alias(
    tmp_path: Path, frontend: str, keywords: str
) -> None:
    """The keywords have no row: the alias's row is compared with their text."""
    _need(frontend)
    alias = f"typedef {keywords} handle;"
    built = [
        _library(
            tmp_path / str(side),
            f"namespace m {{ {alias} {spelled} make({spelled}); "
            f"extern {spelled} value; struct S {{ {spelled} f; }}; "
            f"void take(S *); }}\n",
            f"{keywords} m::make({keywords}) {{ return 0; }} "
            f"{keywords} m::value = 0; void m::take(S *) {{}}",
        )
        for side, spelled in enumerate((keywords, "handle"))
    ]
    live = [_snapshot(b, frontend) for b in built]
    assert compare(*live).changes == []
    assert compare(*reversed(live)).changes == []


@_LINUX_ONLY
@pytest.mark.integration
def test_both_frontends_record_the_same_rows(tmp_path: Path) -> None:
    _need("castxml")
    built = _library(tmp_path / "0", *_texts(_SAME | _DIFFERENT, 0))
    clang, castxml = (
        {
            key: value
            for key, value in (
                _snapshot(built, frontend).cxx_source_names or {}
            ).items()
            if key.startswith(CANONICAL_TYPE)
        }
        for frontend in ("clang", "castxml")
    )
    assert clang == castxml
    assert len(clang) > len(_SAME | _DIFFERENT) * len(_SLOTS)


@pytest.mark.parametrize(
    ("spellings", "canonical"),
    [
        (("int", "signed", "signed int", "int signed"), "int"),
        (("unsigned long", "long unsigned int", "unsigned long int"), "long unsigned"),
        (("signed char",), "char signed"),
        (("char",), "char"),
        (("const char *", "char const *", "char const*"), "char const*"),
        (("char *const", "char * const"), "char* const"),
        (("const volatile int", "int volatile const"), "int const volatile"),
        (("int *[3]", "int*[3]"), "int*[3]"),
        (("int[2][3]",), "int[3][2]"),
        (("float &&",), "float&&"),
    ],
)
def test_keywords_have_one_text(spellings: tuple[str, ...], canonical: str) -> None:
    assert {builtin_canonical_spelling(s) for s in spellings} == {canonical}


@pytest.mark.parametrize(
    "spelling", ["", "const", "H", "ns::H *", "Box<int>", "int (*)(int)", "int[]"]
)
def test_a_name_or_a_function_has_no_keyword_text(spelling: str) -> None:
    assert builtin_canonical_spelling(spelling) is None


@pytest.mark.parametrize("slot", ["result", "parameters", "variable"])
@pytest.mark.parametrize("size", [8, 4])
def test_a_slot_of_another_size_is_kept(slot: str, size: int) -> None:
    """Rows that agree do not hide a size that the compiler gave differently."""

    def snapshot(spelled: str, width: int) -> AbiSnapshot:
        fact = Fact.present(AbiFundamental(FundamentalEncoding.UNSIGNED, width, width))
        function = Function(
            name="f",
            mangled="f",
            return_type=spelled if slot == "result" else "void",
            return_type_abi_fact=fact if slot == "result" else None,
            params=[Param(name="a", type=spelled, type_abi_fact=fact)]
            if slot == "parameters"
            else [],
            visibility=Visibility.PUBLIC,
            is_extern_c=True,
        )
        variable = Variable(name="f", mangled="f", type=spelled, type_abi_fact=fact)
        only = slot == "variable"
        return AbiSnapshot(
            library="lib.so",
            version="1",
            functions=[] if only else [function],
            variables=[variable] if only else [],
            cxx_source_names={
                f"{CANONICAL_TYPE}{slot} f": '["T"]' if slot == "parameters" else "T"
            },
        )

    change = Change(
        kind={
            "result": ChangeKind.FUNC_RETURN_CHANGED,
            "parameters": ChangeKind.FUNC_PARAMS_CHANGED,
            "variable": ChangeKind.VAR_TYPE_CHANGED,
        }[slot],
        symbol="f",
        description="",
    )
    kept = drop_canonical_respellings([change], snapshot("T", 8), snapshot("U", size))
    assert kept == ([change] if size == 4 else [])
