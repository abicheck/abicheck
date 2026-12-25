"""Adding an operator is an overload only of the operators its class shares.

Oracle: the compiler. One client expression is compiled against both
headers. Where it calls another function, or no longer compiles, the added operator
must be reported as an overload.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.compare.operator_operands import OperatorOperands
from abicheck.dumper import dump
from abicheck.model import AbiSnapshot, EnumType, Function, Param, RecordType
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.fact import Fact


def _operator(*types: str, name: str = "operator==", code: str = "eq") -> Function:
    seen: list[str] = []
    encoded = ""
    for t in types:
        if t == "int":
            encoded += "i"
        elif t in seen:
            encoded += "S1_"
        else:
            encoded += f"RK1{t}"
            seen.append(t)
    return Function(
        name=name,
        mangled=f"_Z{code}{encoded}",
        return_type="bool",
        params=[
            Param(
                name="p",
                type=t if t == "int" else f"const {t} &",
                type_identities_fact=Fact.present(() if t == "int" else (t,)),
            )
            for t in types
        ],
    )


def _snap(*functions: Function, **facts: object) -> AbiSnapshot:
    facts.setdefault("types", [RecordType(name=n, kind="struct") for n in "AB"])
    facts.setdefault("cxx_template_defaults", {})
    return AbiSnapshot(
        library="lib.so",
        version="1",
        from_headers=True,
        functions=list(functions),
        **facts,
    )


def _other(
    added: Function, *functions: Function, old: Function | None = None, **facts: object
) -> bool:
    """Whether *added* is an operator of other types than *old*."""
    old = old or _operator("A", "A")
    side = _snap(old, *functions, **facts)
    return OperatorOperands(side, side).of_other_types(old, [added])


@pytest.mark.parametrize(
    ("added", "overload"),
    [
        ([_operator("B", "B")], False),
        ([_operator("B", "int")], False),
        ([_operator("A", "int")], True),
        ([_operator("B", "A")], True),
        ([_operator("B", "B"), _operator("A", "B")], True),
    ],
)
def test_an_overload_shares_an_operand_class(
    added: list[Function], overload: bool
) -> None:
    old = _operator("A", "A")
    result = compare(_snap(old), _snap(old, *added))
    kinds = {change.kind for change in result.changes}
    assert (ChangeKind.OVERLOAD_ADDED in kinds) is overload
    assert ChangeKind.FUNC_ADDED in kinds


_CASES = {
    # What reaches the added operator without reaching the old one is safe.
    "unrelated": ("struct A { int v; }; struct B { int v; };", "x", "A", "B"),
    "numbers": (
        "struct A { int v; A(int); }; struct B { int v; B(int); };",
        "x",
        "A",
        "B",
    ),
    "explicit": (
        "struct B { int v; }; struct A { int v; A(int); explicit A(const B &); };",
        "x",
        "A",
        "B",
    ),
    # An object of a derived class used the base's operator until now.
    "derived": ("struct A { int v; }; struct B : A {};", "y", "A", "B"),
    "constructor": (
        "struct B { int v; }; struct A { int v; A(const B &); };",
        "y",
        "A",
        "B",
    ),
    "constructor_of_base": (
        "struct R { int v; }; struct B : R {}; struct A { int v; A(const R &); };",
        "y",
        "A",
        "B",
    ),
    "inherited_constructor": (
        "struct B { int v; }; struct R { int v; R(const B &); };"
        "struct A : R { using R::R; };",
        "y",
        "A",
        "B",
    ),
    "constructor_template": (
        "struct A { int v; template <class T> A(const T &) : v(1) {} };"
        "struct B { int v; };",
        "y",
        "A",
        "B",
    ),
    "variadic_constructor": (
        "struct A { int v; __attribute__((used)) A(...) : v(0) {} }; struct B { int v; };",
        "y",
        "A",
        "B",
    ),
    "conversion": (
        "struct A { int v; }; struct B { int v; operator A() const; };",
        "y",
        "A",
        "B",
    ),
    "conversion_of_base": (
        "struct A { int v; }; struct R { int v; operator A() const; };struct B : R {};",
        "y",
        "A",
        "B",
    ),
    "conversion_to_derived": (
        "struct A { int v; }; struct D : A {};struct B { int v; operator D() const; };",
        "y",
        "A",
        "B",
    ),
    "conversion_template": (
        "struct A { int v; }; struct B { int v;"
        " template <class T> operator T() const { return T{v}; } };",
        "y",
        "A",
        "B",
    ),
    # Neither class converts to the other; a third converts to both.
    "both_bases": (
        "struct A { int v; }; struct B { int w; }; struct C : A, B {};",
        "z",
        "A",
        "B",
    ),
    "both_constructors": (
        "struct C { int v; }; struct A { int v; A(const C &); };"
        "struct B { int v; B(const C &); };",
        "z",
        "A",
        "B",
    ),
    "enum_constructor": (
        "enum class B { b }; struct A { int v; A(B); operator int() const; };"
        "struct C { operator A() const; operator B() const; };",
        "z",
        "A",
        "B",
    ),
    # The built-in operator had the numbers.
    "enum_operand": ("enum B { b0, b1 }; struct A { int v; A(int); };", "y", "A", "B"),
    "number_conversion": (
        "struct A { int v; }; struct B { int v; operator int() const; };",
        "y",
        "A",
        "B",
    ),
}
_KEEPS = {"unrelated", "numbers", "explicit"}


def _measure(
    root: Path, classes: str, old: str, new: str, client: str, backend: str
) -> tuple[bool, set[ChangeKind]]:
    """Whether *client* compiles to the same calls, and what is reported, when
    ``operator+`` of *new* joins that of *old*."""
    declared = [f"int operator+(const {name} &, const {name} &)" for name in (old, new)]
    return _measure_forms(root, classes, *declared, client, backend)


def _measure_forms(
    root: Path, classes: str, old: str, new: str, client: str, backend: str
) -> tuple[bool, set[ChangeKind]]:
    if not shutil.which(backend):
        pytest.skip(f"{backend} not found")
    chosen, snapshots = [], []
    for side, declared in (("old", [old]), ("new", [old, new])):
        cwd = root / side
        cwd.mkdir()
        api = cwd / "api.h"
        operators = "".join(f"{text};\n" for text in declared)
        api.write_text(f"{classes}\n{operators}")
        bodies = "".join(
            f"{text.rpartition(';')[2]} {{ return 0; }}\n" for text in declared
        )
        (cwd / "api.cpp").write_text(f'#include "api.h"\n{bodies}')
        library = ["g++", "-shared", "-fPIC", "-o", "liba.so", "api.cpp"]
        subprocess.run(library, cwd=cwd, check=True)
        (cwd / "use.cpp").write_text('#include "api.h"\n' + client)
        compiler = ["g++", "-std=c++17", "-c", "use.cpp"]
        built = subprocess.run(compiler, cwd=cwd, capture_output=True)
        listed = subprocess.run(
            ["nm", "-u", "use.o"], cwd=cwd, capture_output=True, text=True
        )
        chosen.append(None if built.returncode else listed.stdout)
        snapshots.append(
            dump(
                cwd / "liba.so",
                headers=[api],
                public_headers=[api],
                version=side,
                header_backend=backend,
            )
        )
    assert chosen[0] is not None
    kinds = {change.kind for change in compare(*snapshots).changes}
    return chosen[0] == chosen[1], kinds


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("case", sorted(_CASES))
def test_an_expression_with_a_new_meaning_is_an_overload(
    tmp_path: Path, case: str, backend: str
) -> None:
    classes, operand, old_class, new_class = _CASES[case]
    use = {"x": old_class, "y": new_class, "z": "C"}[operand]
    client = f"auto f({use} &a) {{ return a + a; }}\n"
    keeps, kinds = _measure(tmp_path, classes, old_class, new_class, client, backend)
    assert keeps is (case in _KEEPS)
    assert (ChangeKind.OVERLOAD_ADDED in kinds) is not keeps


@pytest.mark.integration
@pytest.mark.known_gap_canary
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize(
    "client",
    [
        "struct C : A, B {};\nauto f(C &a) { return a + a; }\n",
        "auto f() { return &operator+; }\n",
    ],
)
def test_a_client_class_of_both_types_is_not_reported(
    tmp_path: Path, client: str, backend: str
) -> None:
    """The gap: the header names neither the client's class nor its use."""
    classes = _CASES["unrelated"][0]
    keeps, kinds = _measure(tmp_path, classes, "A", "B", client, backend)
    assert not keeps
    assert kinds == {ChangeKind.FUNC_ADDED}


_PLAIN = "struct A { int v; }; struct B { int v; };"
_BOOL = "struct A { int v; }; struct B { int v; explicit operator bool() const; };"
#: case -> (classes, the operator there was, the added one, the client's use)
_FORMS = {
    # The built-in form took the operands until now.
    "negation": (_BOOL, "bool operator!(const A &)", "bool operator!(const B &)", "!b"),
    "conjunction": (
        _BOOL,
        "bool operator&&(const A &, const A &)",
        "bool operator&&(const B &, const B &)",
        "b && b",
    ),
    "explicit_is_no_operand": (
        _BOOL,
        "bool operator<(const A &, const A &)",
        "bool operator<(const B &, const B &)",
        "bool(b) < bool(b)",
    ),
    "address": (_PLAIN, "int operator&(const A &)", "int operator&(const B &)", "&b"),
    "comma": (
        _PLAIN,
        "int operator,(const A &, const A &)",
        "int operator,(const B &, const B &)",
        "(b, b)",
    ),
    # A template took them.
    "beside_a_template": (
        _PLAIN + "template <class T> int operator%(const T &, const T &);",
        "int operator%(const A &, const A &)",
        "int operator%(const B &, const B &)",
        "b % b",
    ),
    "template_added": (
        "struct A { int v; }; struct D : A {}; struct B { int v; };",
        "int operator%(const A &, const A &)",
        "template <class T> int operator%(const T &, const T &);"
        "template <> int operator%<B>(const B &, const B &)",
        "d % d",
    ),
    "unrelated": (
        _PLAIN,
        "int operator%(const A &, const A &)",
        "int operator%(const B &, const B &)",
        "a % a",
    ),
    # Only Clang lists a class template the header never instantiates.
    "template_of_both": (
        _PLAIN + "template <class T> struct Any { T t;"
        " operator A() const { return A{1}; } operator B() const { return B{1}; } };",
        "int operator%(const A &, const A &)",
        "int operator%(const B &, const B &)",
        "any % any",
    ),
}
_FORMS_KEPT = {"explicit_is_no_operand", "unrelated"}


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("case", sorted(_FORMS))
def test_what_an_operand_meant_before(tmp_path: Path, case: str, backend: str) -> None:
    classes, old, new, use = _FORMS[case]
    operand = "Any<int> any;" if "any" in use else "D d;" if "d %" in use else ""
    client = f"auto f(A &a, B &b) {{ {operand} return {use}; }}\n"
    keeps, kinds = _measure_forms(tmp_path, classes, old, new, client, backend)
    assert keeps is (case in _FORMS_KEPT)
    # docs/contribute/known-gaps.md, "Two client uses": when this fails, the gap
    # is closed; delete the exception and its sentence there.
    gap = (case, backend) == ("template_of_both", "castxml")
    assert (ChangeKind.OVERLOAD_ADDED in kinds) is (not keeps and not gap)


# -- the proof on stated facts


def test_what_is_not_modelled_may_convert() -> None:
    added = _operator("B", "B")
    assert _other(added)
    assert not _other(added, cxx_template_defaults=None)
    assert not _other(added, types=[RecordType(name="B", kind="struct")])
    for base in ("Unseen", "Mixin<A>"):
        derived = RecordType(name="A", kind="struct", bases=[base])
        assert not _other(added, types=[derived, RecordType(name="B", kind="struct")])


@pytest.mark.parametrize(
    ("template", "other"),
    [
        ("function A::A(void (const type-param-0 &))", False),
        ("function B::operator type-parameter-0-0(type-param-0 () const)", False),
        ("function A::operator==(bool (type-param-0))", True),
        ("function A::operator new(void *(type-param-0))", True),
        ("function A::set(void (type-param-0))", True),
        ("class A", True),
    ],
)
def test_a_member_template_that_converts(template: str, other: bool) -> None:
    table = {template: (None,)}
    assert _other(_operator("B", "B"), cxx_template_defaults=table) is other


def test_a_new_enum_has_no_old_use() -> None:
    def side(*enums: str) -> AbiSnapshot:
        return _snap(old, enums=[EnumType(name=name) for name in enums])

    old = _operator("A", "A", name="operator|", code="or")
    added = _operator("B", "B", name="operator|", code="or")
    assert OperatorOperands(side(), side("B")).of_other_types(old, [added])
    assert not OperatorOperands(side("B"), side("B")).of_other_types(old, [added])


def test_an_exchanged_operand_counts() -> None:
    types = [RecordType(name=n, kind="struct") for n in "ABC"]
    types.append(RecordType(name="D", kind="struct", bases=["A", "C"]))
    types.append(RecordType(name="E", kind="struct", bases=["B", "F"]))
    types.append(RecordType(name="F", kind="struct"))
    for name, code, other in (
        ("operator==", "eq", False),
        ("operator+", "pl", True),
    ):
        old = _operator("A", "B", name=name, code=code)
        added = _operator("F", "C", name=name, code=code)
        assert _other(added, old=old, types=types) is other


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("compare", "7compare"),
        ("operator int", "cvi"),
        ("operator new", "nw"),
        ("operator()", "cl"),
    ],
)
def test_a_function_named_by_its_name_is_never_excused(name: str, code: str) -> None:
    added = _operator("B", "B", name=name, code=code)
    assert not _other(added, old=_operator("A", "A", name=name, code=code))


def test_unresolved_operands_are_never_excused() -> None:
    old, added = _operator("A", "A"), _operator("B", "B")
    added.params[0].type_identities_fact = None
    assert not _other(added, old=old)
    assert not _other(old, old=added)
