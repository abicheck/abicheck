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


def _read() -> dict:
    return {
        "kind": "DeclStmt",
        "inner": [
            {
                "kind": "VarDecl",
                "inner": [
                    {
                        "kind": "VAArgExpr",
                        "type": {"qualType": "real", "desugaredQualType": "double"},
                        "inner": [_ref(id="args")],
                    }
                ],
            }
        ],
    }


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
