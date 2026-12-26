# SPDX-License-Identifier: Apache-2.0
"""What takes the place of a member a using-declaration named.

Each row is a class ``D`` that lost ``using B::m;``. The answers are those of
[class.member.lookup] and [over.match]; a compiler gives them for the same
classes in ``tests/test_class_member_client_oracle_integration.py``.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from abicheck.compare.source_names import diff_source_names
from abicheck.model import (
    AbiSnapshot,
    AccessLevel,
    Fact,
    Function,
    Param,
    RecordType,
    TypeField,
    source_name_table as keys,
)


def _fn(owner: str, params: str = "int", returns: str = "int", **extra: Any):
    code = {"int": "i", "long": "l", "char": "c", "": "v"}
    types = [p for p in params.split(",") if p]
    letters = "".join(code[t.rstrip("=")] for t in types) or "v"
    return Function(
        name=f"{owner}::m",
        mangled=f"_ZN{len(owner)}{owner}1mE{letters}",
        return_type=returns,
        params=[
            Param(
                name=f"p{i}", type=t.rstrip("="), default="0" if t[-1] == "=" else None
            )
            for i, t in enumerate(types)
        ],
        **extra,
    )


def _class(name: str, *bases: str, **extra: Any) -> RecordType:
    access = Fact.present(dict.fromkeys(bases, extra.pop("base_access", "public")))
    return RecordType(
        name=name,
        kind="struct",
        bases=list(bases),
        virtual_bases=[],
        base_access_fact=access,
        **extra,
    )


def _lost(
    row: list[str], types: list[RecordType], *functions: Function, **table: Any
) -> bool:
    base = _class("B", fields=[TypeField(name="x", type="int", offset_bits=0)])
    old = AbiSnapshot(
        library="l",
        version="1",
        types=[base, _class("D", "B")],
        functions=[_fn("B")],
        cxx_source_names={
            f"using D::{row[2]}": json.dumps([row]),
            "nonpublic-bases D": json.dumps(["B"]),
            keys.SCOPE_NAMES_MODELLED: "",
        },
    )
    new = AbiSnapshot(
        library="l",
        version="2",
        types=[base, *types],
        functions=[_fn("B"), *functions],
        cxx_source_names={keys.SCOPE_NAMES_MODELLED: "", **table},
    )
    kinds = {c.kind.value for c in diff_source_names(old, new)}
    assert kinds <= {"using_declaration_removed"}
    return bool(kinds)


M = ["function", "B", "m", "(int)", "_ZN1B1mEi", "public"]
PRIVATE = {"access": AccessLevel.PRIVATE}
D = _class("D")


@pytest.mark.parametrize(
    ("functions", "lost"),
    [
        ([_fn("D")], False),
        ([_fn("D", **PRIVATE)], True),
        ([_fn("D", is_deleted=True)], True),
        ([_fn("D", returns="void")], True),
        ([_fn("D", "int,int=")], False),
        ([_fn("D", "int,int")], True),
        ([_fn("D", "char")], True),
        ([_fn("D", is_explicit=True, is_static=True)], True),
        ([_fn("D", is_static=True)], False),
        ([_fn("D", ref_qualifier="&&")], True),
        ([], True),
        # A private overload of the same call wins over nothing else.
        ([_fn("D"), _fn("D", "char", **PRIVATE)], False),
        ([_fn("D", "long"), _fn("D", **PRIVATE)], True),
    ],
)
def test_the_class_s_own_functions(functions, lost) -> None:
    assert _lost(M, [D], *functions) is lost


@pytest.mark.parametrize(
    ("bases", "lost"),
    [
        ([], True),
        (["C"], False),
        (["B"], False),
        (["C2"], False),
        # Two bases that both have it: the name is ambiguous.
        (["C", "E"], True),
        # A base with no record may be the one that has it.
        (["Unseen"], False),
    ],
)
def test_an_inherited_function(bases, lost) -> None:
    types = [_class("C"), _class("E"), _class("C2", "C"), _class("D", *bases)]
    assert _lost(M, types, _fn("C"), _fn("E")) is lost


def test_a_nonpublic_base_lends_nothing() -> None:
    types = [_class("C"), _class("D", "C", base_access="private")]
    rows = {"nonpublic-bases D": json.dumps(["C"])}
    assert _lost(M, types, _fn("C"), **rows)
    # A using-declaration of its own makes the member public again.
    moved = json.dumps([["function", "C", "m", "(int)", "_ZN1C1mEi", "public"]])
    assert not _lost(M, types, _fn("C"), **rows, **{"using D::m": moved})


@pytest.mark.parametrize(
    ("fields", "lost"),
    [
        ([TypeField(name="x", type="int", offset_bits=0)], False),
        ([TypeField(name="x", type="long", offset_bits=0)], True),
        ([TypeField(name="x", type="int", offset_bits=0, **PRIVATE)], True),
        ([], True),
    ],
)
def test_a_data_member(fields, lost) -> None:
    row = ["field", "B", "x", "", "", "public"]
    assert _lost(row, [_class("D", fields=fields)]) is lost


def test_a_function_template_the_base_declares_is_no_proof() -> None:
    types = [_class("C"), _class("D", "C")]
    assert _lost(M, types, **{f"{keys.TEMPLATE_FUNCTION}C::m": "[]"})
