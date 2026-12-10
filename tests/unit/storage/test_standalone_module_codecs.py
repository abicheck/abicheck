# SPDX-License-Identifier: Apache-2.0
"""Validation of persisted Fortran and LLVM module evidence."""

from typing import Any

import pytest

from abicheck.storage.fortran_module_facts import FORTRAN_MODULE
from abicheck.storage.llvm_bitcode_facts import LLVM_BITCODE


def _replace(document: dict[str, Any], path: tuple[str | int, ...], value: Any) -> None:
    entry: Any = document
    for key in path[:-1]:
        entry = entry[key]
    entry[path[-1]] = value


def _fortran_module() -> dict[str, Any]:
    return {
        "name": "example",
        "imports": ["invoke", "limit", "enabled", "value", "run", "machine"],
        "integer_parameters": [{"name": "limit", "kind": 4, "value": 16}],
        "logical_parameters": [{"name": "enabled", "kind": 4, "value": True}],
        "procedures": [
            {
                "name": "invoke",
                "flavor": "subroutine",
                "arguments": ["action", "target"],
                "argument_details": [
                    {
                        "type_spec": "PROCEDURE",
                        "rank": 0,
                        "callback": {"flavor": "subroutine", "arguments": []},
                    },
                    None,
                ],
            }
        ],
        "records": [
            {
                "name": "value",
                "components": [{"name": "tag", "type_spec": "INTEGER 4"}],
                "layout": {"target": "x86_64", "byte_size": 4, "offsets": [["tag", 0]]},
            }
        ],
        "generics": [{"name": "run", "specifics": ["invoke"]}],
        "operators": [{"name": "assignment(=)", "specifics": ["invoke"]}],
        "machine_procedures": [
            {
                "name": "machine",
                "is_function": False,
                "result_type": "",
                "arguments": ["integer"],
                "formal_optionality": [["value", True]],
            }
        ],
    }


def _llvm_module() -> dict[str, Any]:
    return {
        "target": "x86_64-unknown-linux-gnu",
        "data_layout": "e-p:64:64",
        "reader_version": [19, 1, 7],
        "definitions": {
            "call": [["void", []], [["ptr", [["byval", "%record"]]]], False, 0, 0, 0]
        },
        "callable_layouts": {"call": [[], [["byval", [4, 4, "{i32}"]]]]},
        "declarations": {"callee": [["void", []], [], False, 0, 0, 0]},
        "referenced_declarations": ["callee"],
        "globals": {"limit": ["i32", True, 0, 0, 0, 0, 4]},
        "integer_initializers": {"limit": "i32 16"},
        "global_layouts": {"limit": [4, 4, "i32"]},
        "global_imports": {
            "objects": {"other": ["i32", False, 0, 0, 0, 0, 4]},
            "layouts": {"other": [4, 4, "i32"]},
            "referenced": ["other"],
        },
    }


@pytest.mark.parametrize(
    ("codec", "document"),
    [(FORTRAN_MODULE, _fortran_module), (LLVM_BITCODE, _llvm_module)],
    ids=("fortran", "llvm"),
)
def test_standalone_module_codec_round_trip(codec, document):
    observed = codec.decode(document())
    assert codec.decode(codec.encode(observed)) == observed


@pytest.mark.parametrize(
    ("path", "value", "error"),
    [
        (("imports",), ["invoke", "invoke"], "module name or imports"),
        (("imports", 0), "", "list of names"),
        (("integer_parameters",), {}, "module integer_parameters"),
        (("integer_parameters", 0), None, "integer_parameters entry"),
        (("integer_parameters", 0, "name"), "unknown", "integer_parameters name"),
        (("integer_parameters", 0, "kind"), 0, "integer parameter declaration"),
        (("integer_parameters", 0, "value"), True, "integer parameter declaration"),
        (("logical_parameters", 0, "value"), 1, "logical parameter declaration"),
        (
            ("logical_parameters", 0, "name"),
            "limit",
            "conflicting Fortran parameter types",
        ),
        (("procedures", 0, "flavor"), "program", "procedure declaration"),
        (("procedures", 0, "argument_details"), [None], "procedure argument details"),
        (("procedures", 0, "argument_details", 0), [], "formal argument"),
        (
            ("procedures", 0, "argument_details", 0, "rank"),
            True,
            "formal argument type or rank",
        ),
        (
            ("procedures", 0, "argument_details", 0, "callback"),
            [],
            "callback interface",
        ),
        (
            ("procedures", 0, "argument_details", 0, "callback"),
            {"flavor": "implicit", "arguments": [None]},
            "callback signature",
        ),
        (("records", 0, "components"), {}, "record components"),
        (("records", 0, "components", 0), "tag", "record component"),
        (("records", 0, "components", 0, "type_spec"), 4, "record component"),
        (("records", 0, "layout"), [], "record layout"),
        (("records", 0, "layout", "byte_size"), -1, "record size or target"),
        (("records", 0, "layout", "offsets"), [["tag"]], "record field offset"),
        (("records", 0, "layout", "offsets"), [["tag", 5]], "record field offset"),
        (
            ("records", 0, "layout", "offsets"),
            [["tag", 0], ["tag", 4]],
            "record field offset",
        ),
        (("operators", 0, "name"), "invoke", "operator interface"),
        (("operators", 0, "specifics"), [], "operator interface"),
        (("machine_procedures", 0, "arguments", 0), 4, "machine procedure"),
        (("machine_procedures", 0, "formal_optionality"), {}, "formal optionality"),
        (
            ("machine_procedures", 0, "formal_optionality", 0),
            ["arg", 1],
            "optional formal",
        ),
    ],
)
def test_fortran_codec_rejects_invalid_inventory(path, value, error):
    document = _fortran_module()
    _replace(document, path, value)
    with pytest.raises(TypeError, match=error):
        FORTRAN_MODULE.decode(document)


@pytest.mark.parametrize(
    ("path", "value", "error"),
    [
        (("target",), 64, "module target or data layout"),
        (("reader_version",), [19, 1], "reader version"),
        (("reader_version", 2), -1, "reader version"),
        (("definitions",), [], "function inventory"),
        (("definitions", "call", 0), "void", "ABI slot"),
        (("definitions", "call", 2), 1, "function ABI record"),
        (("callable_layouts", "call"), [[]], "callable layouts"),
        (("callable_layouts", "call", 1), None, "ABI slot layouts"),
        (("callable_layouts", "call", 1, 0), ["byval"], "ABI slot layout entry"),
        (("callable_layouts", "call", 1, 0, 0), "sret", "ABI slot layout name"),
        (("definitions", "call", 1, 0, 1), [["align", True]], "ABI attribute"),
        (
            ("declarations",),
            {"call": [["void", []], [], False, 0, 0, 0]},
            "both declared and defined",
        ),
        (("referenced_declarations",), ["unknown"], "declaration references"),
        (("referenced_declarations",), ["callee", "callee"], "declaration references"),
        (("global_imports",), [], "global import inventory"),
        (("global_imports", "objects"), None, "global import declarations"),
        (
            ("global_imports", "objects"),
            {"limit": ["i32", False, 0, 0, 0, 0, 4]},
            "global import declarations",
        ),
        (("globals",), [], "global object inventory"),
        (("globals", "limit", 1), 1, "global object ABI record"),
        (("global_layouts",), [], "global object layout inventory"),
        (
            ("global_layouts",),
            {"unknown": [4, 4, "i32"]},
            "global object layout record",
        ),
        (("global_layouts", "limit", 1), 0, "object layout record"),
        (("global_layouts", "limit", 2), "", "object layout record"),
        (("integer_initializers",), {"unknown": "i32 16"}, "initializer inventory"),
        (("integer_initializers", "limit"), "i64 16", "initializer inventory"),
    ],
)
def test_llvm_codec_rejects_invalid_inventory(path, value, error):
    document = _llvm_module()
    _replace(document, path, value)
    with pytest.raises(TypeError, match=error):
        LLVM_BITCODE.decode(document)
