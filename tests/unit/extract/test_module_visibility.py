# SPDX-License-Identifier: Apache-2.0
"""What clang's AST of a module interface says an importer can name.

``tests/test_module_cxx_exports.py`` judges the same against importers clang
compiles; these trees state the shapes one at a time."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from abicheck.extract.headers.clang.module_exports import (
    module_export_rows,
    stamp_module_exports,
)
from abicheck.extract.module_private_types import (
    mark_module_private_types,
    nameable_type_origins,
)
from abicheck.model import AbiSnapshot, EnumType, Function, RecordType, ScopeOrigin
from abicheck.model.source_name_table import MODULE_EXPORT, module_private_names


def node(kind: str, name: str = "", *inner: Any, **extra: Any) -> dict[str, Any]:
    out = {"kind": kind, "isHidden": True, "inner": list(inner), **extra}
    return {**out, "name": name} if name else out


def export(*inner: Any) -> dict[str, Any]:
    return node("ExportDecl", "", *inner)


def unit(tmp_path: Path, *inner: Any, text: str = "export module m;\n") -> Any:
    file = tmp_path / "a.cppm"
    file.write_text(text)
    first = {**inner[0], "loc": {"file": str(file)}}
    return {"kind": "TranslationUnitDecl", "inner": [None, first, *inner[1:]]}


@pytest.mark.parametrize(
    "kind",
    ["CXXRecordDecl", "ClassTemplateDecl", "ConceptDecl", "EnumDecl", "VarDecl"]
    + ["FunctionTemplateDecl", "TypeAliasDecl", "VarTemplateDecl", "TypedefDecl"],
)
def test_every_named_declaration_is_a_row(tmp_path: Path, kind: str) -> None:
    inside = node("NamespaceDecl", "n", node(kind, "A"), export(node(kind, "B")))
    root = unit(tmp_path, export(node(kind, "C")), inside)
    assert module_export_rows(root) == {
        "n::A": ("m", False),
        "n::B": ("m", True),
        "C": ("m", True),
    }


def test_an_exported_redeclaration_exports_the_name(tmp_path: Path) -> None:
    root = unit(tmp_path, export(node("EnumDecl", "E")), node("EnumDecl", "E"))
    assert module_export_rows(root) == {"E": ("m", True)}


@pytest.mark.parametrize("kind", ["UsingDecl", "UsingDirectiveDecl", "ImportDecl"])
def test_an_indirect_export_leaves_the_rest_undecided(
    tmp_path: Path, kind: str
) -> None:
    hidden = node("CXXRecordDecl", "A")
    root = unit(tmp_path, export(node("VarDecl", "v")), hidden, export(node(kind)))
    assert module_export_rows(root) == {"v": ("m", True)}


def test_nothing_is_read_outside_a_primary_interface(tmp_path: Path) -> None:
    parts = (export(node("VarDecl", "v")), node("VarDecl", "w"))
    assert module_export_rows(unit(tmp_path, *parts, text="export module m:p;")) == {}
    assert module_export_rows(unit(tmp_path, *parts, text="module m;")) == {}
    assert module_export_rows(None) == {}
    implicit = node("TypedefDecl", "t", isImplicit=True)
    assert module_export_rows(unit(tmp_path, export(), implicit, node("VarDecl"))) == {}


def test_functions_are_stamped_by_symbol(tmp_path: Path) -> None:
    root = unit(
        tmp_path,
        export(node("FunctionDecl", "f", mangledName="_ZW1m1fv")),
        node("LinkageSpecDecl", "", node("FunctionDecl", "g", mangledName="g")),
    )
    functions = [
        Function(name=n, mangled=n, return_type="int") for n in ("_ZW1m1fv", "g", "h")
    ]
    stamp_module_exports(root, functions)
    assert [f.module_export for f in functions] == [("m", True), ("m", False), None]


def test_an_interface_that_exports_nothing_is_still_read(tmp_path: Path) -> None:
    linkage = node(
        "LinkageSpecDecl",
        "",
        node("FunctionDecl", "g", mangledName="g"),
        isHidden=False,
    )
    function = Function(name="g", mangled="g", return_type="int")
    stamp_module_exports(unit(tmp_path, linkage), [function])
    assert function.module_export == ("m", False)


def test_an_unexported_type_is_private_and_leaks_nowhere() -> None:
    table = {
        f"{MODULE_EXPORT}n::H": '["m", false]',
        f"{MODULE_EXPORT}E": '["m", false]',
        f"{MODULE_EXPORT}P": '["m", true]',
    }
    public = ScopeOrigin.PUBLIC_HEADER
    records = [
        RecordType(name="H", qualified_name="n::H", kind="struct", origin=public),
        RecordType(name="P", kind="struct", origin=public),
    ]
    enums = [EnumType(name=n, members=[], origin=public) for n in ("E", "F")]
    snapshot = AbiSnapshot(
        library="l", version="1", types=records, enums=enums, cxx_source_names=table
    )
    assert module_private_names(table) == {"n::H", "E"}
    assert module_private_names(None) == frozenset()
    mark_module_private_types(snapshot)
    private = ScopeOrigin.PRIVATE_HEADER
    assert [r.origin for r in records] == [private, public]
    assert [e.origin for e in enums] == [private, public]
    assert nameable_type_origins(snapshot) == [("P", public), ("F", public)]
    snapshot.cxx_source_names = None
    mark_module_private_types(snapshot)
    assert ("H", private) in nameable_type_origins(snapshot)
