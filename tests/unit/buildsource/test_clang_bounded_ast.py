# SPDX-License-Identifier: Apache-2.0
"""Bounded source observations from Clang AST facts, without a compiler."""

from __future__ import annotations

from itertools import product

import pytest

from abicheck.buildsource.source_abi_payload import TLS_FIRST_CALL
from abicheck.buildsource.source_extractors.clang_member_pointer import (
    collect_member_pointer_targets,
)
from abicheck.buildsource.source_extractors.clang_nested_rethrow import _Catch
from abicheck.buildsource.source_extractors.clang_scalar_history import (
    collect_scalar_histories,
)
from abicheck.buildsource.source_extractors.clang_tls_first_return import (
    collect_tls_first_returns,
)
from abicheck.buildsource.source_extractors.clang_tls_teardown import (
    _private_record_definitions,
)


def _ref(identifier: str) -> dict:
    return {"kind": "DeclRefExpr", "referencedDecl": {"id": identifier}}


def _integer(value: int) -> dict:
    return {"kind": "IntegerLiteral", "value": str(value)}


def _var(identifier: str, spelling: str, *initializer: dict, **attributes) -> dict:
    return {
        "kind": "VarDecl",
        "id": identifier,
        "type": {"qualType": spelling},
        "inner": list(initializer),
        **attributes,
    }


@pytest.mark.parametrize(
    ("value", "local_type", "load_kind", "storage", "expected"),
    [
        (1, "unsigned int", "LValueToRValue", "", "data member A::slot"),
        (2, "const unsigned int", "LValueToRValue", "", "null member pointer"),
        (1, "int", "LValueToRValue", "", None),
        (1, "volatile unsigned int", "NoOp", "", None),
        (1, "unsigned int", "LValueToRValue", "register", None),
    ],
)
def test_member_pointer_selector_requires_a_supported_local_load(
    value: int, local_type: str, load_kind: str, storage: str, expected: str | None
) -> None:
    selector = _var("selector", "unsigned int", _integer(value), storageClass="static")
    member = {"kind": "FieldDecl", "id": "slot", "name": "slot"}
    local = _var(
        "local",
        local_type,
        {
            "kind": "ImplicitCastExpr",
            "castKind": load_kind,
            "inner": [_ref("selector")],
        },
        storageClass=storage,
    )
    condition = {
        "kind": "BinaryOperator",
        "opcode": "==",
        "inner": [_ref("local"), _integer(1)],
    }
    address = {
        "kind": "UnaryOperator",
        "opcode": "&",
        "type": {"qualType": "int A::*"},
        "inner": [_ref("slot")],
    }
    null = {
        "kind": "ImplicitCastExpr",
        "castKind": "NullToMemberPointer",
        "inner": [{"kind": "CXXNullPtrLiteralExpr"}],
    }
    access = {
        "kind": "FunctionDecl",
        "mangledName": "_Z6selectv",
        "inner": [
            {
                "kind": "CompoundStmt",
                "inner": [
                    {"kind": "DeclStmt", "inner": [local]},
                    {
                        "kind": "IfStmt",
                        "inner": [
                            condition,
                            {"kind": "ReturnStmt", "inner": [address]},
                        ],
                    },
                    {"kind": "ReturnStmt", "inner": [null]},
                ],
            }
        ],
    }
    root = {
        "kind": "TranslationUnitDecl",
        "inner": [
            selector,
            {"kind": "CXXRecordDecl", "name": "A", "inner": [member]},
            access,
        ],
    }
    actual = collect_member_pointer_targets(root)
    assert actual == ({} if expected is None else {"_Z6selectv": {"": expected}})


@pytest.mark.parametrize(
    ("previous_type", "payload_type", "storage", "supported"),
    [
        ("unsigned int", "int", "", True),
        ("int", "int", "", False),
        ("unsigned int", "unsigned int", "", False),
        ("unsigned int", "double", "", False),
        ("unsigned int", "int", "register", False),
    ],
)
def test_scalar_history_preserves_unsigned_wrap_and_an_opaque_payload(
    previous_type: str, payload_type: str, storage: str, supported: bool
) -> None:
    previous = {
        "kind": "BinaryOperator",
        "opcode": "-",
        "type": {"qualType": "unsigned int"},
        "inner": [_ref("counter"), _integer(1)],
    }
    condition = {
        "kind": "BinaryOperator",
        "opcode": "==",
        "inner": [_ref("previous"), _integer(0)],
    }
    result = {
        "kind": "ConditionalOperator",
        "inner": [condition, _ref("copy"), _integer(7)],
    }
    body = [
        {
            "kind": "DeclStmt",
            "inner": [_var("counter", "unsigned int", storageClass="static")],
        },
        {
            "kind": "DeclStmt",
            "inner": [_var("previous", previous_type, previous, storageClass=storage)],
        },
        {"kind": "DeclStmt", "inner": [_var("copy", payload_type, _ref("payload"))]},
        {"kind": "UnaryOperator", "opcode": "++", "inner": [_ref("counter")]},
        {"kind": "ReturnStmt", "inner": [result]},
    ]
    root = {
        "inner": [
            {
                "kind": "FunctionDecl",
                "mangledName": "observe",
                "type": {"qualType": "int (unsigned int, int)"},
                "inner": [
                    {"kind": "ParmVarDecl", "id": "selector"},
                    {"kind": "ParmVarDecl", "id": "payload"},
                    {"kind": "CompoundStmt", "inner": body},
                ],
            }
        ]
    }
    expected = {}
    if supported:
        for count in range(1, 5):
            for history in product("012", repeat=count):
                expected[",".join(history)] = "argument[1]" if count == 2 else "7"
    assert collect_scalar_histories(root) == {"observe": expected}


@pytest.mark.parametrize(
    ("mode", "mask", "opcode", "branch", "accepted", "escaping"),
    [
        (1, 1, "&", {"kind": "CXXThrowExpr"}, True, "12"),
        (2, 1, "&", {"kind": "CXXThrowExpr"}, True, None),
        (1, 1, "&", {"kind": "ReturnStmt"}, False, None),
        (1, 0, "&", {"kind": "CXXThrowExpr"}, False, None),
        (1, 1, "|", {"kind": "CXXThrowExpr"}, False, None),
    ],
)
def test_rethrow_only_executes_a_supported_bit_guard(
    mode: int,
    mask: int,
    opcode: str,
    branch: dict,
    accepted: bool,
    escaping: str | None,
) -> None:
    catch = _Catch("factory", "12", "hook", set(), "mode", mode)
    predicate = {
        "kind": "BinaryOperator",
        "opcode": opcode,
        "inner": [_ref("mode"), _integer(mask)],
    }
    assert catch.walk([{"kind": "IfStmt", "inner": [predicate, branch]}]) is accepted
    assert catch.escaping == escaping


@pytest.mark.parametrize("duplicate", [False, True])
def test_tls_record_index_distinguishes_forward_declarations_and_ambiguous_definitions(
    duplicate: bool,
) -> None:
    private_record = {
        "kind": "CXXRecordDecl",
        "name": "Guard",
        "completeDefinition": True,
    }
    forward = {"kind": "CXXRecordDecl", "name": "Guard"}
    nodes = [
        {"kind": "NamespaceDecl", "name": "external", "inner": [private_record]},
        {"kind": "NamespaceDecl", "inner": [forward, private_record]},
    ]
    if duplicate:
        nodes.append({"kind": "NamespaceDecl", "inner": [dict(private_record)]})
    expected = None if duplicate else {"(anonymous namespace)::Guard": private_record}
    assert _private_record_definitions(nodes) == expected


@pytest.mark.parametrize(
    ("local", "construction", "initializer", "expected"),
    [
        (True, "CXXConstructExpr", "CallExpr", {"first": {TLS_FIRST_CALL: "23"}}),
        (False, "CXXConstructExpr", "CallExpr", {}),
        (True, "InitListExpr", "CallExpr", {}),
        (True, "CXXConstructExpr", "IntegerLiteral", {}),
    ],
)
def test_first_tls_return_requires_a_private_implicitly_constructed_object(
    local: bool, construction: str, initializer: str, expected: dict
) -> None:
    source = _var(
        "source", "int", _integer(23), storageClass="static", mangledName="source"
    )
    helper = {
        "kind": "FunctionDecl",
        "id": "helper",
        "mangledName": "_ZN12_GLOBAL__N_16helperEv",
        "inner": [
            {
                "kind": "CompoundStmt",
                "inner": [
                    {
                        "kind": "ReturnStmt",
                        "inner": [{**_ref("source"), "id": "read-source"}],
                    }
                ],
            }
        ],
    }
    field = {
        "kind": "FieldDecl",
        "id": "value",
        "type": {"qualType": "int"},
        "inner": [
            {"kind": initializer, "inner": [{**_ref("helper"), "id": "read-helper"}]}
        ],
    }
    record = {
        "kind": "CXXRecordDecl",
        "name": "Counter",
        "completeDefinition": True,
        "definitionData": {"isAggregate": True},
        "inner": [field],
    }
    variable = _var(
        "counter",
        "Counter",
        {"kind": construction},
        tls="dynamic",
        mangledName="_ZN12_GLOBAL__N_17counterE" if local else "counter",
    )
    member = {
        "kind": "MemberExpr",
        "referencedMemberDecl": "value",
        "inner": [{**_ref("counter"), "id": "read-counter"}],
    }
    first = {
        "kind": "FunctionDecl",
        "id": "first",
        "mangledName": "first",
        "inner": [
            {
                "kind": "CompoundStmt",
                "inner": [
                    {
                        "kind": "ReturnStmt",
                        "inner": [
                            {
                                "kind": "UnaryOperator",
                                "opcode": "++",
                                "isPostfix": True,
                                "inner": [member],
                            }
                        ],
                    }
                ],
            }
        ],
    }
    root = {
        "inner": [
            {"kind": "NamespaceDecl", "inner": [source, helper, record, variable]},
            first,
        ]
    }
    assert collect_tls_first_returns(root) == expected
