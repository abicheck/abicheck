"""Slots whose C or C++ meaning differs from what their text suggests.

Each row states by hand what the language says about two headers of one library;
every evidence lane has to agree.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_same_type_spelling import _LANES, _build, _compare

pytestmark = pytest.mark.integration

_FIELD_RETYPED = "type_field_type_changed"


def _record(tmp_path: Path, lane: str, before: str, after: str) -> set[str]:
    header = "enum e {{ A, B = 0xffffffffU }}; struct s {{ {} }}; int f(struct s *p);\n"
    source = '#include "lib.h"\nint f(struct s *p) { return p != 0; }\n'
    headers = (header.format(before), header.format(after))
    _build(tmp_path, headers, (source, source), language="c", debug=lane == "dwarf")
    return {str(c["kind"]) for c in _compare(tmp_path, lane, language="c")}


@pytest.mark.parametrize("lane", _LANES)
@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("int n; char d[0];", "int n; char d[];"),
        ("int n; long d[];", "int n; long d[0];"),
    ],
)
def test_an_open_array_has_two_spellings(
    tmp_path: Path, lane: str, before: str, after: str
) -> None:
    assert _record(tmp_path, lane, before, after) == set()


@pytest.mark.parametrize("lane", _LANES)
@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("int n; char d[];", "int n; short d[];"),
        ("int (*o)(char *);", "int (*o)(const char *);"),
        ("void (*o)(int *);", "void (*o)(volatile int *);"),
        ("int (*o)(int);", "int (*o)(long);"),
    ],
)
def test_a_real_field_retype_is_told_as_one(
    tmp_path: Path, lane: str, before: str, after: str
) -> None:
    kinds = _record(tmp_path, lane, before, after)
    assert _FIELD_RETYPED in kinds
    # The qualifier belongs to the callback's parameter, not to the field.
    assert not kinds & {"field_became_const", "field_became_volatile"}


@pytest.mark.parametrize("lane", _LANES)
@pytest.mark.parametrize(
    ("before", "after", "alike"),
    [
        ("unsigned a;", "enum e a;", True),
        ("enum e a;", "unsigned a;", True),
        ("enum e a;", "float a;", False),
    ],
)
def test_an_enum_field_is_its_underlying_type_to_the_abi(
    tmp_path: Path, lane: str, before: str, after: str, alike: bool
) -> None:
    kinds = _record(tmp_path, lane, before, after)
    assert ("abi_equivalent_type_changed" in kinds) is alike
    assert (_FIELD_RETYPED in kinds) is not alike


@pytest.mark.parametrize("lane", _LANES)
@pytest.mark.parametrize(
    ("before", "after", "depends"),
    [
        (
            "unsigned a:1; unsigned b:2;",
            "unsigned a:1; unsigned b:2; unsigned c:3;",
            False,
        ),
        (
            "unsigned a:3; unsigned b:4;",
            "unsigned a:3; unsigned b:4; unsigned c:1;",
            False,
        ),
        ("unsigned a:7;", "unsigned a:7; unsigned c:2;", True),
        ("char a; int b; char t;", "char a; int b; char t; char u;", True),
    ],
)
def test_a_bit_in_an_occupied_byte_does_not_depend_on_packing(
    tmp_path: Path, lane: str, before: str, after: str, depends: bool
) -> None:
    """``sizeof`` of the packed record grows exactly in the ``depends`` rows.
    DWARF states the compiled layout, so nothing is left to verify there."""
    kinds = _record(tmp_path, lane, before, after)
    unverified = depends and lane != "dwarf"
    assert ("layout_build_config_unverified" in kinds) is unverified


_CLASSES = """
struct A {{ A(); virtual ~A(); virtual {} int g(); }};
struct B : public A {{ B(); ~B(); int f() const; }};
int use(A *);
"""
_CLASS_SOURCE = """#include "lib.h"
A::A() {{}} A::~A() {{}} int A::f() const {{ return 1; }} int A::g() {{ return 2; }}
B::B() {{}} B::~B() {{}} int B::f() const {{ return 3; }}
int use(A *a) {{ return a->f(); }}
"""


@pytest.mark.parametrize("lane", _LANES)
@pytest.mark.parametrize(
    "spelling",
    ["auto f() const -> int;", "auto f() const noexcept(false) -> int;"],
)
def test_a_trailing_result_keeps_its_overrides(
    tmp_path: Path, lane: str, spelling: str
) -> None:
    headers = (_CLASSES.format("int f() const;"), _CLASSES.format(spelling))
    source = _CLASS_SOURCE.format()
    _build(tmp_path, headers, (source, source), debug=lane == "dwarf")
    assert _compare(tmp_path, lane) == []


@pytest.mark.parametrize("lane", _LANES)
@pytest.mark.parametrize(
    ("before", "after", "changed"), [("int", "double", True), ("int", "int", False)]
)
def test_decltype_names_the_type_not_its_operand(
    tmp_path: Path, lane: str, before: str, after: str, changed: bool
) -> None:
    header = "inline {0} h() {{ return 1; }}\n{1} f();\n"
    headers = (
        header.format(before, "decltype(h())"),
        header.format(after, "decltype(h())" if changed else after),
    )
    source = '#include "lib.h"\ndecltype(h()) f() { return 1; }\n'
    _build(tmp_path, headers, (source, source), debug=lane == "dwarf")
    kinds = {
        str(c["kind"]) for c in _compare(tmp_path, lane) if "1f" in str(c["symbol"])
    }
    assert ("func_return_changed" in kinds) is changed
