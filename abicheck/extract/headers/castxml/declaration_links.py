# SPDX-License-Identifier: Apache-2.0
"""Linker labels and contract attributes CastXML drops, from a clang AST.

CastXML writes no attribute of a C function, and in C++ only the ones that it
knows. It also writes no ``asm("...")`` label for a declaration without a C++
mangling: a C one, an ``extern "C"`` one or a file-scope variable. The label
is the only symbol that such a declaration names, so without it the library
appears to lack one export and to have another that no header declares.

The clang parse that the semantics join already runs states both. The facts
are written on copies of the elements, never on the cached tree.
"""

from __future__ import annotations

from typing import Any
from xml.etree.ElementTree import Element

from ....model.cc_attributes import is_cc_attribute
from ..clang.ast_inner import ast_inner
from ..clang.attributes import clang_contract_attributes
from ..clang.context import has_explicit_asm_label, undecorated_symbol

__all__ = ["ASM_LABEL_ATTR", "declaration_rows", "with_declaration_rows"]

#: Marks an element whose ``mangled`` value is an ``asm`` label.
ASM_LABEL_ATTR = "asm_label"

#: ``calling_convention`` reads these from the preprocessed text, with the
#: argument positions that the AST does not print.
_READ_ELSEWHERE = frozenset({"nonnull", "returns_nonnull"})

_FUNCTIONS = frozenset(
    {
        "FunctionDecl",
        "CXXMethodDecl",
        "CXXConstructorDecl",
        "CXXDestructorDecl",
        "CXXConversionDecl",
    }
)
_ELEMENTS = frozenset(
    {
        "Function",
        "OperatorFunction",
        "Method",
        "OperatorMethod",
        "Constructor",
        "Destructor",
        "Converter",
        "Variable",
    }
)

DeclarationRows = dict[str, dict[str, Any]]


def _joined_attributes(node: dict[str, Any]) -> set[str]:
    return {
        token
        for token in clang_contract_attributes(node)
        if token.partition("(")[0] not in _READ_ELSEWHERE and not is_cc_attribute(token)
    }


def declaration_rows(clang_root: dict[str, Any], *, cxx: bool) -> DeclarationRows:
    """``{"labels": {key: [symbol, linkage]}, "attributes": {key: tokens}}``.

    The key is what CastXML writes for the declaration: its mangled name, or
    ``:name`` where CastXML writes none. The attributes of several
    declarations of one function accumulate."""
    labels: dict[str, list[str]] = {}
    attributes: dict[str, set[str]] = {}

    def record(node: dict[str, Any], c_linkage: bool, scoped: bool) -> None:
        function = node["kind"] in _FUNCTIONS
        name, symbol = str(node.get("name") or ""), undecorated_symbol(node)
        if not name or not symbol:
            return
        # A file-scope variable of C++ has no written mangling either.
        unnamed = c_linkage or (not function and not scoped)
        labelled = has_explicit_asm_label(node)
        if unnamed and labelled:
            labels[f":{name}"] = [symbol, "C" if c_linkage else "C++"]
        if function and (tokens := _joined_attributes(node)):
            attributes.setdefault(f":{name}" if unnamed else symbol, set()).update(
                tokens
            )

    def walk(node: dict[str, Any], c_linkage: bool, scoped: bool) -> None:
        for child in ast_inner(node):
            if not isinstance(child, dict) or child.get("isImplicit"):
                continue
            kind = child.get("kind")
            if kind in _FUNCTIONS or kind == "VarDecl":
                record(child, c_linkage, scoped)
            elif kind == "LinkageSpecDecl":
                walk(child, child.get("language") == "C", scoped)
            elif kind == "CXXRecordDecl":
                # [dcl.link]/4: a member never has C linkage.
                walk(child, False, True)
            elif kind == "NamespaceDecl":
                walk(child, c_linkage, True)

    walk(clang_root, not cxx, False)
    return {
        "labels": labels,
        "attributes": {key: sorted(found) for key, found in attributes.items()},
    }


def _joined(el: Element, labels: Any, attributes: Any) -> Element:
    key = el.get("mangled") or f":{el.get('name', '')}"
    label, tokens = labels.get(key), attributes.get(key)
    if el.tag not in _ELEMENTS or not (label or tokens):
        return el
    joined = Element(el.tag, dict(el.attrib))
    joined.extend(list(el))
    joined.text, joined.tail = el.text, el.tail
    if label:
        joined.set("mangled", label[0])
        joined.set("language_linkage", label[1])
        joined.set(ASM_LABEL_ATTR, "1")
    if tokens and el.tag != "Variable":
        present = el.get("attributes", "").split()
        joined.set("attributes", " ".join([*tokens, *present]))
    return joined


def with_declaration_rows(root: Element, rows: object) -> Element:
    """*root* with the joined facts, or *root* itself where there are none."""
    if not isinstance(rows, dict) or not (rows.get("labels") or rows.get("attributes")):
        return root
    carried = Element(root.tag, dict(root.attrib))
    carried.text, carried.tail = root.text, root.tail
    labels, attributes = rows.get("labels") or {}, rows.get("attributes") or {}
    carried.extend([_joined(el, labels, attributes) for el in root])
    return carried
