# SPDX-License-Identifier: Apache-2.0
"""Scope and persistence of the L4 direct variadic-read fact."""

from __future__ import annotations

import pytest

from abicheck.buildsource.source_abi import SourceAbiSurface, SourceAbiTu
from abicheck.buildsource.source_extractors.clang_variadic import (
    collect_variadic_protocols,
)
from abicheck.buildsource.source_link import link_source_abi


def _ref(**decl: str) -> dict:
    return {"kind": "DeclRefExpr", "referencedDecl": decl}


def _call(name: str, list_id: str = "args") -> dict:
    return {"kind": "CallExpr", "inner": [_ref(name=name), _ref(id=list_id)]}


def _read(list_id: str = "args") -> dict:
    return {
        "kind": "DeclStmt",
        "inner": [
            {
                "kind": "VarDecl",
                "inner": [
                    {
                        "kind": "VAArgExpr",
                        "type": {"qualType": "real", "desugaredQualType": "double"},
                        "inner": [_ref(id=list_id)],
                    }
                ],
            }
        ],
    }


def _block(*statements: dict) -> dict:
    return {"kind": "CompoundStmt", "inner": list(statements)}


def _tag(value: str) -> dict:
    return {"kind": "IntegerLiteral", "value": value}


def _equals(left: dict, right: dict) -> dict:
    return {"kind": "BinaryOperator", "opcode": "==", "inner": [left, right]}


def _if(test: dict, *bodies: dict) -> dict:
    return {"kind": "IfStmt", "inner": [test, *bodies]}


def _protocol(statements: list[dict]) -> tuple[dict, dict]:
    definition = {
        "kind": "FunctionDecl",
        "mangledName": "entry",
        "variadic": True,
        "inner": [
            {"kind": "ParmVarDecl", "id": "key"},
            {"kind": "ParmVarDecl", "id": "other"},
            _block(
                {"kind": "DeclStmt", "inner": [{"kind": "VarDecl", "id": "args"}]},
                _call("__builtin_va_start"),
                *statements,
            ),
        ],
    }
    return collect_variadic_protocols({"inner": [definition]})


_KEY = _ref(id="key")
_FALLBACK = _block(_call("__builtin_va_end"), {"kind": "ReturnStmt"})
_READ_BRANCH = _block(_read(), *_FALLBACK["inner"])


@pytest.mark.parametrize(
    ("statements", "cases"),
    [
        (
            [
                _if(
                    _equals(_tag("1"), _KEY),
                    _READ_BRANCH,
                    _if(_equals(_KEY, _tag("2")), _READ_BRANCH, _FALLBACK),
                )
            ],
            {"0:1": "double", "0:2": "double"},
        ),
        (
            [
                _if(_equals(_KEY, _tag("1")), _READ_BRANCH),
                _if(_equals(_ref(id="other"), _tag("2")), _READ_BRANCH),
                *_FALLBACK["inner"],
            ],
            {},
        ),
        (
            [
                _if(_equals(_KEY, _tag("1")), _READ_BRANCH),
                _if(_equals(_KEY, _tag("1")), _READ_BRANCH),
                *_FALLBACK["inner"],
            ],
            {},
        ),
        ([_if(_equals(_KEY, _tag("2147483648")), _READ_BRANCH, _FALLBACK)], {}),
        ([_if(_equals(_KEY, _tag("1")), _READ_BRANCH)], {}),
        (
            [
                {"kind": "DeclStmt", "inner": [{"kind": "VarDecl", "inner": [_KEY]}]},
                _if(_equals(_KEY, _tag("1")), _READ_BRANCH, _FALLBACK),
            ],
            {},
        ),
    ],
)
def test_retained_variadic_tags_are_disjoint_and_bounded(
    statements: list[dict], cases: dict
) -> None:
    assert _protocol(statements) == ({"entry": ""}, {"entry": cases} if cases else {})


@pytest.mark.parametrize(
    ("tail", "cases"),
    [
        ([{"kind": "DefaultStmt", "inner": [_FALLBACK]}], {"0:1": "double"}),
        ([{"kind": "DefaultStmt", "inner": [_call("__builtin_va_end")]}], {}),
        ([{"kind": "CaseStmt", "inner": [_tag("2"), {"kind": "BreakStmt"}]}], {}),
        ([], {}),
    ],
)
def test_variadic_switch_requires_each_path_to_return(
    tail: list[dict], cases: dict
) -> None:
    tag = {"kind": "ConstantExpr", "inner": [_tag("1")]}
    first = {"kind": "CaseStmt", "inner": [tag, _READ_BRANCH]}
    switch = {"kind": "SwitchStmt", "inner": [_KEY, _block(first, *tail)]}
    assert _protocol([switch]) == ({"entry": ""}, {"entry": cases} if cases else {})


@pytest.mark.parametrize(
    ("callee", "format_string", "cases"),
    [
        ("__builtin_strcmp", '"%f"', {'0:"%f"': "double"}),
        ("__builtin_strcmp", '"%f %d"', {}),
        ("compare_format", '"%f"', {}),
    ],
)
def test_variadic_format_equality_needs_a_known_single_conversion(
    callee: str, format_string: str, cases: dict
) -> None:
    literal = {"kind": "StringLiteral", "value": format_string}
    call = {"kind": "CallExpr", "inner": [_ref(name=callee), literal, _KEY]}
    test = _equals(_tag("0"), call)
    assert _protocol([_if(test, _READ_BRANCH, _FALLBACK)]) == (
        {"entry": ""},
        {"entry": cases} if cases else {},
    )


@pytest.mark.parametrize(
    ("before", "source", "list_id", "after", "expected"),
    [
        ([], "args", "copy", [_call("__builtin_va_end", "copy")], "double"),
        ([], "uninitialized", "copy", [_call("__builtin_va_end", "copy")], ""),
        ([], "args", "args", [_call("__builtin_va_end", "copy")], ""),
        ([], "args", "copy", [], ""),
        (
            [],
            "args",
            "copy",
            [_call("escape", "copy"), _call("__builtin_va_end", "copy")],
            "",
        ),
        ([_call("__builtin_va_end", "copy")], "args", "copy", [], ""),
    ],
)
def test_variadic_copy_requires_a_live_source_and_a_single_balanced_read(
    before: list[dict], source: str, list_id: str, after: list[dict], expected: str
) -> None:
    copy = _call("__builtin_va_copy", "copy")
    copy["inner"].append(_ref(id=source))
    statements = [
        {"kind": "DeclStmt", "inner": [{"kind": "VarDecl", "id": "copy"}]},
        copy,
        *before,
        _read(list_id),
        *after,
        *_FALLBACK["inner"],
    ]
    assert _protocol(statements) == ({"entry": expected}, {})


@pytest.mark.parametrize(
    ("middle", "last", "expected"),
    [
        ([_read()], _call("__builtin_va_end"), "double"),
        ([{"kind": "IfStmt", "inner": [_read()]}], _call("__builtin_va_end"), ""),
        ([_read(), _read()], _call("__builtin_va_end"), ""),
        ([{"kind": "ReturnStmt"}, _read()], _call("__builtin_va_end"), ""),
        ([_call("forward"), _read()], _call("__builtin_va_end"), ""),
        ([_read()], _call("__builtin_va_end", "other"), ""),
    ],
)
def test_direct_read_scope(middle: list[dict], last: dict, expected: str) -> None:
    statements = [
        {"kind": "DeclStmt", "inner": [{"kind": "VarDecl", "id": "args"}]},
        _call("__builtin_va_start"),
        *middle,
        last,
        {"kind": "ReturnStmt"},
    ]
    definition = {
        "kind": "FunctionDecl",
        "mangledName": "entry",
        "variadic": True,
        "inner": [{"kind": "CompoundStmt", "inner": statements}],
    }
    declaration = {**definition, "inner": []}
    internal = {**definition, "mangledName": "helper", "storageClass": "static"}
    tree = {"inner": [declaration, definition, internal]}
    assert collect_variadic_protocols(tree) == ({"entry": expected}, {})


@pytest.mark.parametrize("other", ["int", ""])
def test_variadic_read_conflicts_survive_link_and_roundtrip(other: str) -> None:
    first = SourceAbiTu.from_dict(
        SourceAbiTu(variadic_reads={"entry": "double"}).to_dict()
    )
    second = SourceAbiTu(variadic_reads={"entry": other})
    assert first.variadic_reads == {"entry": "double"}
    for tus in ((first, second), (second, first)):
        merged = link_source_abi(tus)
        assert SourceAbiSurface.from_dict(merged.to_dict()).variadic_reads == {
            "entry": ""
        }
    assert SourceAbiSurface.from_dict({}).variadic_reads == {}


def test_selector_facts_roundtrip_and_incompatible_tus_withhold_them() -> None:
    cases = {"entry": {"0:1": "double", "0:2": "int"}}
    first = SourceAbiTu.from_dict(
        SourceAbiTu(variadic_reads={"entry": ""}, variadic_cases=cases).to_dict()
    )
    assert first.variadic_cases == cases
    assert (
        SourceAbiSurface.from_dict(link_source_abi([first]).to_dict()).variadic_cases
        == cases
    )
    other = SourceAbiTu(
        variadic_reads={"entry": ""}, variadic_cases={"entry": {"0:1": "int"}}
    )
    assert link_source_abi([first, other]).variadic_cases == {}


def test_hidden_reader_requires_a_unique_non_exported_definition() -> None:
    caller = SourceAbiTu(
        variadic_reads={"entry": ""}, variadic_cases={"entry": {"0:1": "@reader"}}
    )
    reader = SourceAbiTu(variadic_reads={"@reader": "double"})
    conflict = SourceAbiTu(variadic_reads={"@reader": "int"})
    assert link_source_abi(
        [caller, reader], exported_symbols=["entry"]
    ).variadic_cases == {"entry": {"0:1": "double"}}
    for tus, exports in (
        ([caller], ["entry"]),
        ([caller, reader], ["entry", "reader"]),
        ([caller, reader, conflict], ["entry"]),
    ):
        surface = link_source_abi(tus, exported_symbols=exports)
        assert surface.variadic_cases == {"entry": {"0:1": ""}}
        assert "@reader" not in surface.variadic_reads
