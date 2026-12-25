"""Adding an operator is an overload only of the operators its class shares.

Oracle: the compiler. A use ``a == b`` of the old class calls the same function
before and after, whatever classes the added operators take; an added operator
that shares the class is what may change it.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.compare.operator_operands import operators_of_other_types
from abicheck.model import AbiSnapshot, Function, Param, RecordType
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.fact import Fact

_MANGLED = {"A": "1A", "B": "1B", "int": "i"}


def _operator(*types: str, name: str = "operator==", code: str = "eq") -> Function:
    seen: list[str] = []
    encoded = ""
    for t in types:
        if t == "int":
            encoded += "i"
        elif t in seen:
            encoded += "S1_"
        else:
            encoded += f"RK{_MANGLED[t]}"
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


def _snap(*functions: Function) -> AbiSnapshot:
    return AbiSnapshot(
        library="lib.so", version="1", from_headers=True, functions=list(functions)
    )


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


def test_an_operand_that_converts_to_the_old_class_is_an_overload() -> None:
    old, added = _operator("A", "A"), _operator("B", "B")
    derived = _snap(old)
    derived.declarations.types.append(RecordType(name="A", kind="struct"))
    derived.declarations.types.append(RecordType(name="B", kind="struct", bases=["A"]))
    assert not operators_of_other_types(old, [added], derived)

    taking = Function(
        name="A",
        mangled="_ZN1AC1ERK1B",
        return_type="void",
        params=added.params[:1],
    )
    assert not operators_of_other_types(old, [added], _snap(old, taking))
    converting = Function(
        name="operator A",
        mangled="_ZNK1Bcv1AEv",
        return_type="A",
        return_type_identities_fact=Fact.present(("A",)),
    )
    assert not operators_of_other_types(old, [added], _snap(old, converting))
    assert operators_of_other_types(old, [added], _snap(old))


@pytest.mark.parametrize(
    ("name", "code"),
    [("compare", "7compare"), ("operator int", "cvi"), ("operator new", "nw")],
)
def test_a_function_named_by_its_name_is_never_excused(name: str, code: str) -> None:
    old = _operator("A", "A", name=name, code=code)
    assert not operators_of_other_types(
        old, [_operator("B", "B", name=name, code=code)], _snap(old)
    )


def test_unresolved_operands_are_never_excused() -> None:
    old, added = _operator("A", "A"), _operator("B", "B")
    added.params[0].type_identities_fact = None
    assert not operators_of_other_types(old, [added], _snap(old))
    assert not operators_of_other_types(added, [old], _snap(old))


@pytest.mark.integration
@pytest.mark.parametrize(
    ("added", "operands", "same"),
    [
        ("bool operator==(const B &, const B &);", "A", True),
        ("bool operator==(const B &, int);", "A", True),
        ("bool operator==(A &, const A &);", "A", False),
        # An object of a derived class used the base's operator until now.
        ("bool operator==(const D &, const D &);", "D", False),
    ],
)
def test_the_compiler_calls_the_old_operator(
    tmp_path: Path, added: str, operands: str, same: bool
) -> None:
    header = "struct A {}; struct B {}; struct D : A {};\nbool operator==(const A &, const A &);\n"

    use = f"\nbool use({operands} &a, {operands} &b) {{ return a == b; }}\n"

    def called(text: str) -> str:
        source = tmp_path / "use.cpp"
        source.write_text(header + text + use)
        subprocess.run(
            ["g++", "-c", "-o", "use.o", "use.cpp"], cwd=tmp_path, check=True
        )
        listed = subprocess.run(
            ["nm", "-u", "use.o"], cwd=tmp_path, check=True, capture_output=True
        )
        return listed.stdout.decode()

    assert (called("") == called(added)) is same
