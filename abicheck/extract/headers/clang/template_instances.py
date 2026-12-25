# SPDX-License-Identifier: Apache-2.0
"""Which templated functions a client instantiates itself, and which
``template <>`` specializations the headers write for them.

A specialization the header starts to declare replaces the instantiation a
client made from the definition it saw before. A template that is only declared
has no such instantiation: its specializations are the only definitions.
"""

from __future__ import annotations

import re
from typing import Any

from ....model import source_name_table as keys
from .ast_inner import ast_inner
from .source_spans import source_span_reader
from .template_rows import (
    CLASS_SPECIALIZATIONS,
    is_written_specialization,
    specialization_arguments,
)

__all__ = ["TemplateInstances"]

_BODIES = frozenset({"CompoundStmt", "CXXTryStmt"})
_CALLABLES = frozenset(
    {
        "FunctionDecl",
        "CXXMethodDecl",
        "CXXConstructorDecl",
        "CXXConversionDecl",
        "CXXDestructorDecl",
    }
)
#: What follows the declarator of ``template <> int f(int) = delete;``.
_DELETED = re.compile(r"(?:\s|/\*(?:[^*]|\*(?!/))*\*/|//[^\n]*\n)*=\s*delete\b")
_DELETED_WITHIN = 200


def _children(node: dict[str, Any]) -> list[dict[str, Any]]:
    return [child for child in ast_inner(node) if isinstance(child, dict)]


def _defines(node: dict[str, Any]) -> bool:
    if node.get("kind") == "CXXRecordDecl":
        return node.get("completeDefinition") is True
    if node.get("kind") == "VarDecl":
        if node.get("storageClass") == "static":  # the declaration in its class
            return bool(node.get("inline") or node.get("constexpr"))
        return True
    return bool(
        node.get("explicitlyDefaulted")
        or node.get("explicitlyDeleted")
        or any(child.get("kind") in _BODIES for child in _children(node))
    )


def _is_member_class(node: dict[str, Any]) -> bool:
    return (
        node.get("kind") == "CXXRecordDecl"
        and isinstance(node.get("name"), str)
        and not node.get("isImplicit")
    )


def _member_name(node: dict[str, Any]) -> str:
    return (
        keys.CONSTRUCTOR
        if node.get("kind") == "CXXConstructorDecl"
        else str(node.get("name"))
    )


class TemplateInstances:
    def __init__(self) -> None:
        #: Templated functions and members, by the id of their declaration.
        self._patterns: dict[str, str] = {}
        self._specialized: dict[str, str] = {}
        self._defined: dict[str, tuple[bool, str]] = {}
        #: Instances of class templates, whose members a ``template <>`` names.
        self._owners: dict[str, tuple[str, str]] = {}
        #: Declarations at namespace scope that have a symbol of their own.
        self._outside: list[tuple[dict[str, Any], str, str]] = []
        self._read_span = source_span_reader()

    def pattern(
        self,
        node: dict[str, Any],
        declaration: dict[str, Any],
        qualified: str,
        file: str,
    ) -> None:
        """A function template or a member of a class template: its pattern
        *node*, and the *declaration* clang lists the specializations below."""
        if node.get("kind") == "FieldDecl" or "parentDeclContextId" in node:
            return  # no function, or a member's definition outside its class
        self._patterns[str(node.get("id"))] = qualified
        if declaration.get("kind") == "FunctionTemplateDecl":
            for child in _children(declaration):
                if child.get("kind") in _CALLABLES:
                    self._specialized[str(child.get("id"))] = qualified
        self._define(qualified, _defines(node), file)

    def _define(self, qualified: str, defined: bool, file: str) -> None:
        before, first = self._defined.get(qualified, (False, file))
        self._defined[qualified] = (before or defined, first)

    def _own(self, instance: dict[str, Any], qualified: str) -> None:
        arguments = ", ".join(specialization_arguments(instance, ()))
        self._own_members(instance, qualified, f"{qualified}<{arguments}>")

    def _own_members(
        self, instance: dict[str, Any], qualified: str, spelled: str
    ) -> None:
        """*instance* and its member classes, which have members of their own."""
        self._owners[str(instance.get("id"))] = (qualified, spelled)
        for child in _children(instance):
            if _is_member_class(child):
                name = child["name"]
                self._own_members(child, f"{qualified}::{name}", f"{spelled}::{name}")

    def _members(self, pattern: dict[str, Any], qualified: str, file: str) -> None:
        """The member classes and destructors of a class template's *pattern*,
        which no overload set lists."""
        for child in _children(pattern):
            if child.get("kind") == "CXXDestructorDecl":
                name = f"{qualified}::~{qualified.rpartition('::')[2]}"
            elif _is_member_class(child):
                name = f"{qualified}::{child['name']}"
                self._members(child, name, file)
            else:
                continue
            self._patterns[str(child.get("id"))] = name
            self._define(name, _defines(child), file)

    def owner(self, template: dict[str, Any], qualified: str, file: str) -> None:
        """Clang nests the implicit instances of a class template below it. What
        the source writes stands in its own place, with only a reference here."""
        for child in _children(template):
            kind = child.get("kind")
            if kind == "ClassTemplateDecl":
                self.owner(child, f"{qualified}::{child.get('name')}", file)
            elif kind == "CXXRecordDecl" and template["kind"] == "ClassTemplateDecl":
                self._members(child, qualified, file)
            elif kind in CLASS_SPECIALIZATIONS and child.get("completeDefinition"):
                self._own(child, qualified)
                self.owner(child, qualified, file)

    def declare(self, node: dict[str, Any], qualified: str, file: str) -> None:
        """A declaration at namespace scope: also the definition of a member
        outside its class, and every ``template <>``."""
        kind = node.get("kind")
        if kind in CLASS_SPECIALIZATIONS and not is_written_specialization(node):
            self._own(node, qualified)
        if kind == "FunctionTemplateDecl":
            self._outside.append((node, qualified, file))
            node = next((c for c in _children(node) if c.get("kind") in _CALLABLES), {})
        elif _is_member_class(node) and node.get("completeDefinition"):
            self._outside.append((node, qualified, file))
        elif kind not in _CALLABLES and kind != "VarDecl":
            return
        elif node.get("mangledName") and not node.get("explicitlyDeleted"):
            self._outside.append((node, qualified, file))
        pattern = self._patterns.get(str(node.get("previousDecl")))
        if pattern is not None:
            self._patterns[str(node.get("id"))] = pattern
            self._define(pattern, _defines(node), file)

    def _is_deleted(self, node: dict[str, Any], file: str) -> bool:
        """Clang does not mark a deleted specialization, so read what follows
        its declarator, in the macro that spells it if there is one."""
        if node.get("explicitlyDeleted"):
            return True
        if node.get("kind") not in _CALLABLES or _defines(node):
            return False
        end = (node.get("range") or {}).get("end") or {}
        end = end.get("spellingLoc") or end
        offset, length = end.get("offset"), end.get("tokLen")
        if not isinstance(offset, int) or not isinstance(length, int):
            return False
        start = offset + length
        # The reader has no short read, and a header can end soon after.
        for size in (_DELETED_WITHIN, 40, 9, 8):
            text = self._read_span(end.get("file", file), start, start + size)
            if text is not None:
                return _DELETED.match(text) is not None
        return False

    def _written(self) -> dict[str, tuple[str, str]]:
        """Per symbol, what each ``template <>`` declaration specializes."""
        out: dict[str, tuple[str, str]] = {}
        for node, qualified, file in self._outside:
            owner = self._owners.get(str(node.get("parentDeclContextId")))
            symbol = str(node.get("mangledName") or "")
            if owner is not None:
                qualified = f"{owner[0]}::{_member_name(node)}"
                # A member template and a member class have no symbol.
                symbol = symbol or f"{owner[1]}::{node.get('name')}"
            elif not symbol or not any(
                c.get("kind") == "TemplateArgument" for c in _children(node)
            ):
                continue
            primary = self._specialized.get(str(node.get("id")), qualified)
            if self._is_deleted(node, file):
                primary += keys.DELETED_SPECIALIZATION
            elif node.get("kind") == "CXXRecordDecl":
                primary += keys.CLASS_SPECIALIZATION
            out.setdefault(symbol, (primary, file))
        return out

    def rows(self) -> list[tuple[str, str, str]]:
        return [
            (keys.TEMPLATE_DEFINED + name, "1" if defined else "", file)
            for name, (defined, file) in self._defined.items()
        ] + [
            (keys.FUNCTION_SPECIALIZATION + symbol, name, file)
            for symbol, (name, file) in self._written().items()
        ]
