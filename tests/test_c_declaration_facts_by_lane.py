# SPDX-License-Identifier: Apache-2.0
"""Facts a C declaration writes, read the same by castxml, clang and DWARF.

Three families that a lane used to miss: attributes on a function, an
``aligned`` attribute on a variable whose type is not a builtin, and the two
spellings of a flexible array member. Oracles: the C rules for each attribute,
and the compiler's own ``_Alignof``/``sizeof`` probes in the test.
"""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest

from abicheck.compare.attribute_grades import gained_grade
from abicheck.compare.diagnostic_attributes import grade_lost_attributes
from abicheck.extract.builtin_abi import BuiltinAbi
from abicheck.extract.headers.castxml.preprocessed_text import (
    DECLARATION_FACT_SPELLING,
)
from abicheck.extract.headers.clang.context import _Decl
from abicheck.extract.headers.clang.type_alignment import TypeAlignments
from abicheck.model.c_array_declarators import with_incomplete_bound
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.registry import Verdict
from tests import _lane_compare as lanes

# --- attributes on a function -------------------------------------------------

BODY = "int f(int a){return a;}"
PLAIN = "int f(int);"

#: attribute token: the spellings that all state it.
ATTRIBUTES = {
    "noreturn": (
        "int f(int) __attribute__((noreturn));",
        "__attribute__((__noreturn__)) int f(int);",
        "_Noreturn int f(int);",
        "#define NR __attribute__((noreturn))\nNR int f(int);\n#undef NR",
        "int f(int);\nint f(int) __attribute__((noreturn));",
    ),
    "const": (
        "int f(int) __attribute__((const));",
        "__attribute__((__const__, unused)) int f(int);",
    ),
    "pure": ("int f(int) __attribute__((pure));",),
    "warn_unused_result": ("int f(int) __attribute__((warn_unused_result));",),
    "unavailable": (
        'int f(int) __attribute__((unavailable("gone")));',
        'int f(int) __attribute__((error("gone")));',
    ),
}
#: What a caller compiled against one header may assume about the other.
VERDICTS = {
    ("unavailable", "added"): "API_BREAK",
    ("unavailable", "removed"): "COMPATIBLE",
    ("warn_unused_result", "removed"): "COMPATIBLE",
}


@pytest.mark.parametrize("lane", lanes.HEADER_LANES)
@pytest.mark.parametrize("token", ATTRIBUTES)
@pytest.mark.integration
def test_attribute_added_and_removed(token: str, lane: str, tmp_path: Path) -> None:
    plain = lanes.build_side(tmp_path / "plain", PLAIN, BODY)
    marked = lanes.build_side(tmp_path / "marked", ATTRIBUTES[token][0], BODY)
    for old, new, change in ((plain, marked, "added"), (marked, plain, "removed")):
        result = lanes.compare_sides(old, new, lane)
        assert f"func_contract_attribute_{change}" in result.kinds, result
        assert result.verdict == VERDICTS.get((token, change), "COMPATIBLE_WITH_RISK")


@pytest.mark.parametrize("lane", lanes.HEADER_LANES)
@pytest.mark.parametrize("token", [t for t, texts in ATTRIBUTES.items() if texts[1:]])
@pytest.mark.integration
def test_two_spellings_of_one_attribute_are_equal(
    token: str, lane: str, tmp_path: Path
) -> None:
    texts = ATTRIBUTES[token]
    sides = [
        lanes.build_side(tmp_path / str(i), text, BODY) for i, text in enumerate(texts)
    ]
    for new in sides[1:]:
        assert lanes.compare_sides(sides[0], new, lane).verdict == "NO_CHANGE"


@pytest.mark.parametrize("lane", lanes.HEADER_LANES)
@pytest.mark.integration
def test_a_real_break_beside_an_attribute_stays_breaking(
    lane: str, tmp_path: Path
) -> None:
    old = lanes.build_side(tmp_path / "o", ATTRIBUTES["unavailable"][0], BODY)
    new = lanes.build_side(
        tmp_path / "n", "int f(double);", "int f(double a){return a;}"
    )
    result = lanes.compare_sides(old, new, lane)
    assert (result.verdict, "func_params_changed" in result.kinds) == ("BREAKING", True)


@pytest.mark.parametrize(
    ("tokens", "gained", "lost"),
    [
        (["unavailable"], Verdict.API_BREAK, Verdict.COMPATIBLE),
        (["pure", "unavailable"], Verdict.API_BREAK, None),
        (["noreturn"], None, None),
        ([], None, None),
    ],
)
def test_grade_of_an_attribute_set(tokens, gained, lost) -> None:
    change = Change(
        kind=ChangeKind.FUNC_CONTRACT_ATTRIBUTE_REMOVED, symbol="f", description="d"
    )
    if tokens:
        grade_lost_attributes(change, tokens)
    assert (gained_grade(tokens), change.effective_verdict) == (gained, lost)


@pytest.mark.parametrize(
    ("line", "joins"),
    [
        ("int f(int) __attribute__((const));", True),
        ("__attribute__((nothrow, __malloc__)) int *f(void);", True),
        ("__attribute__ ((__nothrow__)) __attribute__ ((__noreturn__)) int f();", True),
        ("[[gnu::pure]] int f();", True),
        ("[[nodiscard]] int f();", True),
        ("_Noreturn void f(void);", True),
        ('int f(int) __asm__("g");', True),
        # Words of the same spelling outside an attribute.
        ("const char *pure(const char *format, int error);", False),
        ('__attribute__((visibility("default"))) const char *f(void);', False),
        ("typedef int t __attribute__((aligned(8)));", False),
    ],
)
def test_which_text_starts_the_clang_join(line: str, joins: bool) -> None:
    assert bool(DECLARATION_FACT_SPELLING.search(line)) is joins


# --- alignment of a variable --------------------------------------------------

TYPES = (
    "typedef unsigned char u8; struct S { int a; double b; }; union U { long l; };\n"
)
#: declarator with ``%s`` for the name, and its initializer.
VARIABLES = {
    "array": "char %s[16]",
    "typedef_array": "u8 %s[4]",
    "pointer": "const char *%s",
    "function_pointer": "int (*%s)(int)",
    "record": "struct S %s",
    "record_array": "struct S %s[2]",
    "union": "union U %s",
    "builtin": "int %s",
}


# No DWARF lane: a gcc side without a specifier states only a bound, which the
# placement of the other side can satisfy (docs/contribute/known-gaps.md).
@pytest.mark.parametrize("lane", lanes.HEADER_LANES)
@pytest.mark.parametrize("shape", VARIABLES)
@pytest.mark.integration
def test_alignment_attribute_added_and_removed(
    shape: str, lane: str, tmp_path: Path
) -> None:
    declared = VARIABLES[shape] % "v"
    sides = []
    for name, attribute in (("plain", ""), ("raised", "__attribute__((aligned(64)))")):
        header = f"{TYPES}extern {declared} {attribute};"
        source = f'#include "lib.h"\n{declared} {attribute} = {{0}};'
        sides.append(lanes.build_side(tmp_path / name, header, source))
    plain, raised = sides
    for old, new in ((plain, raised), (raised, plain)):
        result = lanes.compare_sides(old, new, lane)
        assert result.verdict == "BREAKING", result
        assert "var_alignment_changed" in result.kinds


ABI = BuiltinAbi(
    plain_char_unsigned=False,
    layout={
        "char": (1, 1),
        "int": (4, 4),
        "double": (8, 8),
        "_Bool": (1, 1),
        "void *": (8, 8),
    },
)


def _field(type_: str, **extra: object) -> dict[str, object]:
    return {"kind": "FieldDecl", "type": {"qualType": type_}, **extra}


def _aligned(bytes_: int | None) -> dict[str, object]:
    inner = [] if bytes_ is None else [{"kind": "ConstantExpr", "value": str(bytes_)}]
    return {"kind": "AlignedAttr", "inner": inner}


def _decl(kind: str, name: str, *inner: object, type_: str = "") -> _Decl:
    node = {"kind": kind, "name": name, "id": f"{kind}:{name}", "inner": list(inner)}
    if kind == "RecordDecl":
        node["completeDefinition"] = True
    if type_:
        node["type"] = {"qualType": type_}
    return _Decl(node=node, scope=[], file="lib.h", access=None)


RECORDS = [
    _decl("RecordDecl", "Plain", _field("int"), _field("double[2]")),
    _decl("RecordDecl", "Raised", _field("char"), _aligned(32)),
    _decl("RecordDecl", "RaisedField", _field("char", inner=[_aligned(16)])),
    _decl("RecordDecl", "Outer", _field("struct Raised")),
    _decl("RecordDecl", "Packed", _field("int"), {"kind": "PackedAttr"}),
    _decl("RecordDecl", "Bits", _field("int", isBitfield=True)),
    _decl("RecordDecl", "Hides", _field("struct Unseen")),
    _decl("RecordDecl", "Twice", _field("int")),
    _decl("RecordDecl", "Twice", _field("double")),
]
TYPEDEFS = [
    _decl("TypedefDecl", "word", type_="int"),
    _decl("TypedefDecl", "words", type_="word[4]"),
    _decl("TypedefDecl", "raised", _aligned(16), type_="int"),
    _decl("TypedefDecl", "most", _aligned(None), type_="int"),
    _decl("TypedefDecl", "loop", type_="loop"),
]


@pytest.mark.parametrize(
    ("spelling", "bits"),
    [
        ("char[16]", 8),
        ("const int[2][3]", 32),
        ("bool", 8),
        ("struct Plain *", 64),
        ("char *const", 64),
        ("int (*[4])(void)", 64),
        ("struct Plain", 64),
        ("volatile struct Plain[]", 64),
        ("struct Raised", 256),
        ("struct RaisedField", 128),
        ("struct Outer", 256),
        ("words", 32),
        ("raised[2]", 128),
        # Unknown, never a guess.
        ("most", None),
        ("loop", None),
        ("struct Packed", None),
        ("struct Bits", None),
        ("struct Hides", None),
        ("struct Twice", None),
        ("struct Unseen", None),
        ("int Plain::*", None),
        ("int &", None),
        ("Box<int>", None),
        ("long", None),
    ],
)
def test_alignment_a_type_gives(spelling: str, bits: int | None) -> None:
    assert TypeAlignments(ABI, TYPEDEFS, RECORDS).of(spelling) == bits


@pytest.mark.known_gap_canary
def test_alignment_of_an_enum_is_unknown_to_clang() -> None:
    assert TypeAlignments(ABI, [], []).of("enum E") is None


def test_a_typedef_named_bool_is_its_own_type() -> None:
    wide = _decl("TypedefDecl", "bool", type_="int")
    assert TypeAlignments(ABI, [wide]).of("bool[2]") == 32


# --- flexible array members ---------------------------------------------------

ELEMENTS = {
    "char": "char data",
    "function_pointer": "void (*data",
    "record": "struct E { int x; } data",
}


@pytest.mark.parametrize("lane", lanes.LANES)
@pytest.mark.parametrize("element", ELEMENTS)
@pytest.mark.parametrize("cxx", [False, True], ids=["c", "cxx"])
@pytest.mark.integration
def test_flexible_array_spellings(
    element: str, cxx: bool, lane: str, tmp_path: Path
) -> None:
    def side(name: str, bound: str) -> Path:
        close = ")(int)" if element == "function_pointer" else ""
        header = f"struct s {{ int n; {ELEMENTS[element]}[{bound}]{close}; }};\n"
        header += ('extern "C" ' if cxx else "") + "int f(struct s *);"
        body = '#include "lib.h"\nint f(struct s *p){return p->n;}'
        return lanes.build_side(tmp_path / name, header, body, cxx=cxx)

    zero, open_, one = side("zero", "0"), side("open", ""), side("one", "1")
    for old, new in itertools.permutations((zero, open_)):
        result = lanes.compare_sides(old, new, lane, cxx=cxx)
        assert result.verdict == "NO_CHANGE", result
    # One element has a size: the record grows.
    result = lanes.compare_sides(open_, one, lane, cxx=cxx)
    assert result.verdict == "BREAKING", result


@pytest.mark.parametrize(
    ("spelling", "expected"),
    [
        ("char[0]", "char[]"),
        ("char[]", "char[]"),
        ("short[0][4]", "short[][4]"),
        ("void (*[0])(int)", "void (*[])(int)"),
        ("char[1]", "char[1]"),
        ("char[10]", "char[10]"),
        ("short[4][0]", "short[4][0]"),
        ("char", "char"),
    ],
)
def test_only_an_outer_zero_bound_is_open(spelling: str, expected: str) -> None:
    assert with_incomplete_bound(spelling) == expected
