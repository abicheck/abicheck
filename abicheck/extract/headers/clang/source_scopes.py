# SPDX-License-Identifier: Apache-2.0
"""Collect how scopes offer names, for ``model/source_name_table``.

What a using-declaration, an alias, an inline namespace or a C-linkage
declaration in a namespace makes spellable, and which nested types a caller
may not spell at all.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import Any

from ....model import source_name_table as keys
from .ast_inner import ast_inner
from .context import node_file, undecorated_symbol

__all__ = ["scope_entries"]

_RECORDS = {"CXXRecordDecl"}
_TYPES = {
    *_RECORDS,
    "ClassTemplateDecl",
    "EnumDecl",
    "TypedefDecl",
    "TypeAliasDecl",
    "TypeAliasTemplateDecl",
}
_ALIASES = {"TypedefDecl", "TypeAliasDecl"}
_NAMED = _TYPES | {
    "ConceptDecl",
    "FunctionDecl",
    "FunctionTemplateDecl",
    "VarDecl",
    "VarTemplateDecl",
}
_METHODS = {
    "CXXMethodDecl",
    "CXXConversionDecl",
    "CXXConstructorDecl",
    "CXXDestructorDecl",
}
#: Expressions whose lookup, or whose template arguments, the AST leaves out.
_OPAQUE = {
    "CXXDependentScopeMemberExpr",
    "CXXUnresolvedConstructExpr",
    "DependentScopeDeclRefExpr",
    "OffsetOfExpr",
    "UnresolvedLookupExpr",
    "UnresolvedMemberExpr",
}
_RANK = {"public": 0, "protected": 1, "private": 2}
_WORD = re.compile(r"[A-Za-z_]\w*")
#: Namespaces whose private members are never the library's.
_FOREIGN = {"std", "__gnu_cxx", "__cxxabiv1"}


def _narrower(outer: str, inner: str) -> str:
    return max(outer, inner, key=lambda access: _RANK.get(access, 0))


def _member_access(record: dict[str, Any]) -> Iterator[tuple[dict[str, Any], str]]:
    running = "private" if record.get("tagUsed") == "class" else "public"
    for child in ast_inner(record):
        if child.get("kind") == "AccessSpecDecl":
            running = str(child.get("access") or running)
        yield child, running


def _type_text(node: dict[str, Any]) -> str:
    return str((node.get("type") or {}).get("qualType") or "")


def _friend_class(node: dict[str, Any]) -> str:
    """The class ``friend struct F;`` names, in full where clang resolved it."""
    written = node.get("type") or {}
    text = str(written.get("desugaredQualType") or written.get("qualType") or "")
    return text.removeprefix("struct ").removeprefix("class ").removeprefix("::")


def _aliased(node: dict[str, Any]) -> str | None:
    """The id of the class or enumeration *node* is exactly another name of."""
    children = [c for c in ast_inner(node) if str(c.get("kind")).endswith("Type")]
    while len(children) == 1:
        current = children[0]
        if current.get("kind") in {"RecordType", "EnumType"}:
            decl = current.get("decl") or {}
            if decl.get("kind") in {"CXXRecordDecl", "EnumDecl"}:
                return str(decl.get("id"))
            return None
        if current.get("kind") not in {"ElaboratedType", "UsingType", "TypedefType"}:
            return None
        children = [
            c for c in ast_inner(current) if str(c.get("kind")).endswith("Type")
        ]
    return None


@dataclass(frozen=True)
class _Place:
    """Where a node sits: its scope names, access, and enclosing function."""

    path: tuple[str, ...] = ()
    access: str = "public"
    member: bool = False
    function: str = ""

    def body(self, function: str) -> _Place:
        """Inside *function*, or an expression: nothing there is private."""
        return _Place(self.path, member=self.member, function=function)


class _Scopes:
    def __init__(self, root: dict[str, Any]) -> None:
        self.entries: list[tuple[str, str, str]] = [(keys.SCOPES_MODELLED, "", "")]
        self._ids: dict[str, str] = {}
        self._offers: list[tuple[str, str, str]] = []
        self._c_names: dict[str, dict[str, str]] = defaultdict(dict)
        #: Unreferenced so far: row suffix -> ``(class, leaf name, file)``.
        self._private: dict[str, tuple[str, str, str]] = {}
        #: Row suffix of a private enumeration -> its enumerators.
        self._enumerated: dict[str, set[str]] = {}
        #: ``(class, leaf)`` of members the class also offers more widely.
        self._shared: set[tuple[str, str]] = set()
        #: Classes that let another class use their private members, and the
        #: function names each class befriends.
        self._befriends: set[str] = set()
        self._friends: dict[str, set[str]] = defaultdict(set)
        #: Class -> the classes it befriends, and the files that say so.
        self._friend_classes: dict[str, tuple[set[str], set[str]]] = defaultdict(
            lambda: (set(), set())
        )
        #: Class -> file, for a class with a private constructor or mutable
        #: member; and those with a member template, whose uses an
        #: instantiation decides.
        self._guarded: dict[str, str] = {}
        self._generic: set[str] = set()
        #: Inline namespace -> the files that open it; namespace -> its types.
        self._inline: dict[str, set[str]] = {}
        self._types: dict[str, set[str]] = defaultdict(set)
        self._namespace(root, (), "", False)
        for name, files in self._inline.items():
            types = json.dumps(sorted(self._types.get(name, ())))
            self.entries += (
                (keys.INLINE_NAMESPACE + name, types, file) for file in files
            )
        for owner, (names, files) in self._friend_classes.items():
            value = json.dumps(sorted(names))
            self.entries += ((keys.FRIEND + owner, value, f) for f in files)
        self._emit_offers()
        self._emit_c_names()
        self._emit_closed()
        if self._private:
            self._emit_unused(root)

    def _namespace(
        self, node: dict[str, Any], scope: tuple[str, ...], file: str, c_linkage: bool
    ) -> str:
        for child in ast_inner(node):
            file = node_file(child, file)
            kind, name = child.get("kind"), str(child.get("name") or "")
            qualified = "::".join((*scope, name))
            if kind in {"LinkageSpecDecl", "ExportDecl"}:
                nested = c_linkage
                if kind == "LinkageSpecDecl":
                    nested = child.get("language") == "C"
                file = self._namespace(child, scope, file, nested)
                continue
            if kind == "NamespaceDecl":
                if name and child.get("isInline"):
                    self._inline.setdefault(qualified, set()).add(file)
                # An unnamed namespace offers its names to no other file.
                if name:
                    file = self._namespace(child, (*scope, name), file, c_linkage)
                    continue
            elif kind == "UsingShadowDecl":
                target = str((child.get("target") or {}).get("id"))
                self._offers.append(("::".join(scope), target, file))
            elif kind in _NAMED and name and not child.get("isImplicit"):
                self._ids[str(child.get("id"))] = qualified
                if kind in _TYPES:
                    self._types["::".join(scope)].add(name)
                if kind in _ALIASES and (target_id := _aliased(child)):
                    self._offers.append((qualified, "=" + target_id, file))
                if c_linkage and kind in {"FunctionDecl", "VarDecl"}:
                    symbol = undecorated_symbol(child) or name
                    self._c_names[symbol].setdefault(qualified, file)
                if kind in _RECORDS:
                    self._record(child, (*scope, name), file, "public", False)
                elif kind == "EnumDecl":
                    self._enumerators(child, scope)
                elif kind == "ClassTemplateDecl":
                    for pattern in ast_inner(child):
                        if pattern.get("kind") in _RECORDS:
                            self._record(pattern, (*scope, name), file, "public", True)
            # clang writes a file name only where it changes, so every node is
            # visited; a skipped subtree would leave the next one misfiled.
            file = _last_file(child, file)
        return file

    def _enumerators(self, node: dict[str, Any], scope: tuple[str, ...]) -> None:
        for child in ast_inner(node):
            if child.get("kind") == "EnumConstantDecl":
                self._ids[str(child.get("id"))] = "::".join(
                    (*scope, str(child.get("name")))
                )

    def _record(
        self,
        node: dict[str, Any],
        scope: tuple[str, ...],
        file: str,
        access: str,
        template: bool,
    ) -> None:
        if not node.get("completeDefinition"):
            return
        owner = "::".join(scope)
        foreign = scope[0] in _FOREIGN
        here = file
        for child, written in _member_access(node):
            here = node_file(child, here)
            kind, name = child.get("kind"), str(child.get("name") or "")
            effective = _narrower(access, written)
            qualified = f"{owner}::{name}"
            if kind == "FriendDecl":
                functions = [
                    str(c.get("name"))
                    for c in ast_inner(child)
                    if c.get("kind") == "FunctionDecl"
                ]
                self._friends[owner].update(functions)
                if not functions:
                    self._befriends.add(owner)
                    if (befriended := _friend_class(child)) and not foreign:
                        self._friend_classes[owner][0].add(befriended)
                        self._friend_classes[owner][1].add(here)
            if str(kind).endswith("TemplateDecl"):
                self._generic.add(owner)
            if name and effective != "private":
                self._shared.add((owner, name))
            if name and not child.get("isImplicit"):
                if kind in _TYPES:
                    if effective != "public":
                        self.entries.append(
                            (keys.NONPUBLIC_TYPE + qualified, effective, here)
                        )
                    if kind in _RECORDS:
                        self._record(child, (*scope, name), here, effective, template)
                    elif kind == "ClassTemplateDecl":
                        for pattern in ast_inner(child):
                            if pattern.get("kind") in _RECORDS:
                                self._record(
                                    pattern, (*scope, name), here, effective, True
                                )
                if effective == "private" and not template and not foreign:
                    self._candidate(child, kind, name, qualified, owner, here)
            here = _last_file(child, here)

    def _candidate(
        self,
        node: dict[str, Any],
        kind: Any,
        name: str,
        qualified: str,
        owner: str,
        file: str,
    ) -> None:
        if kind == "CXXConstructorDecl" or node.get("mutable"):
            self._guarded.setdefault(owner, file)
        elif kind in _RECORDS | _ALIASES | {"EnumDecl", "FunctionTemplateDecl"}:
            row = f"type {qualified}"
            self._private.setdefault(row, (owner, name, file))
            if kind == "EnumDecl":
                self._enumerated.setdefault(row, set()).update(
                    str(child.get("name"))
                    for child in ast_inner(node)
                    if child.get("kind") == "EnumConstantDecl"
                )
        elif kind == "VarDecl" or (kind == "CXXMethodDecl" and not node.get("virtual")):
            if symbol := undecorated_symbol(node):
                self._private.setdefault(f"symbol {symbol}", (owner, name, file))

    def _emit_offers(self) -> None:
        offered: dict[str, tuple[set[str], str]] = {}
        for scope, target, file in self._offers:
            named = self._ids.get(target.removeprefix("="))
            if named is None:
                continue
            name = scope
            if not target.startswith("="):
                leaf = named.rpartition("::")[2]
                name = f"{scope}::{leaf}" if scope else leaf
            offered.setdefault(name, (set(), file))[0].add(named)
        for name, (targets, file) in offered.items():
            self.entries.append(
                (keys.SCOPE_NAME + name, json.dumps(sorted(targets)), file)
            )

    def _emit_c_names(self) -> None:
        for symbol, names in self._c_names.items():
            if any("::" in name for name in names):
                for name, file in names.items():
                    self.entries.append((keys.C_LINKAGE_NAME + name, symbol, file))

    # -- private members nothing outside the class's private part refers to

    def _emit_closed(self) -> None:
        for owner, file in self._guarded.items():
            befriending = self._befriends | {o for o, f in self._friends.items() if f}
            if not any(
                _within(owner, scope) or _within(scope, owner)
                for scope in befriending | self._generic
            ):
                row = f"{keys.UNUSED_PRIVATE}closed {owner}"
                self.entries.append((row, "", file))

    def _emit_unused(self, root: dict[str, Any]) -> None:
        references = _References(self._private, self._enumerated)
        references.collect(root)
        for row, (owner, name, file) in self._private.items():
            words = {name, *self._enumerated.get(row, ())}
            if words & references.words or (owner, name) in self._shared:
                continue
            if any(_within(owner, granting) for granting in self._befriends):
                continue
            if row.startswith("type ") and (
                any(_within(owner, scope) for scope in references.opaque_scopes)
                or any(
                    _within(owner, granting) and names & references.opaque_functions
                    for granting, names in self._friends.items()
                )
            ):
                continue
            if name in references.stored:
                # A private member of the enumeration type holds its bytes, not
                # the values of its enumerators.
                if row not in self._enumerated:
                    continue
                row = f"values {row.removeprefix('type ')}"
            self.entries.append((keys.UNUSED_PRIVATE + row, "", file))


def _within(name: str, scope: str) -> bool:
    return name == scope or name.startswith(f"{scope}::") or not scope


def _last_file(node: dict[str, Any], file: str) -> str:
    """The file clang's writer was at after *node*."""
    for child in ast_inner(node):
        if isinstance(child, dict):
            file = _last_file(child, node_file(child, file))
    return file


class _References:
    """The words by which any code or non-private declaration names a member.

    A leaf name alone decides, so a homonym also counts as a use.
    """

    def __init__(
        self,
        private: dict[str, tuple[str, str, str]],
        enumerated: dict[str, set[str]],
    ) -> None:
        self._leaves = {name for _, name, _ in private.values()}
        self._leaves.update(*enumerated.values())
        self._own = {
            private[row][1]: {private[row][1], *names}
            for row, names in enumerated.items()
        }
        self._read: set[str] = set()
        self.words: set[str] = set()
        #: Members named only by the type of a private data member.
        self.stored: set[str] = set()
        #: Classes, or namespaces of an out-of-line member, holding an
        #: expression whose names the AST does not spell; and the free
        #: functions that hold one.
        self.opaque_scopes: set[str] = set()
        self.opaque_functions: set[str] = set()

    def collect(self, root: dict[str, Any]) -> None:
        for child in ast_inner(root):
            self._visit(child, _Place(), "")

    def _note(self, text: str, own: str) -> None:
        if own:
            named = self._leaves.intersection(_WORD.findall(text))
            self.words |= named - self._own.get(own, {own})
        elif text not in self._read:
            self._read.add(text)
            self.words |= self._leaves.intersection(_WORD.findall(text))

    def _foreign(self, node: dict[str, Any]) -> None:
        """Only an instantiation's arguments can name a member from here."""
        for child in ast_inner(node):
            if child.get("kind") == "TemplateArgument":
                self._note(_type_text(child), "")
            self._foreign(child)

    def _visit(self, node: dict[str, Any], place: _Place, own: str) -> None:
        kind, name = str(node.get("kind")), str(node.get("name") or "")
        if node.get("isImplicit") and kind.endswith("Decl"):
            return
        if kind == "NamespaceDecl":
            if not place.path and name in _FOREIGN:
                self._foreign(node)
                return
            inner = replace(place, path=(*place.path, name) if name else place.path)
            for child in ast_inner(node):
                self._visit(child, inner, own)
            return
        method = kind in _METHODS
        # An out-of-line definition repeats a member already read in its class.
        private = place.access == "private" or (method and not place.member)
        # An enumerator belongs to its enumeration, whose name it keeps here.
        member = kind.endswith("Decl") and kind != "EnumConstantDecl"
        if private and member and name in self._leaves:
            own = name
        plain_method = private and method and not node.get("virtual")
        if private and kind == "FieldDecl":
            self._field(_type_text(node))
        elif not plain_method:
            self._spellings(node, own)
        if kind.endswith("Expr"):
            self._expression(node, kind, place, own)
        if kind in {"CXXRecordDecl", "ClassTemplateSpecializationDecl"} and name:
            for child, written in _member_access(node):
                access = _narrower(place.access, written)
                inner = _Place((*place.path, name), access, True)
                self._visit(child, inner, own)
            return
        inner = place
        if kind in {"FunctionDecl", *_METHODS}:
            inner = place.body(kind if method else name)
        elif kind.endswith("Expr"):
            inner = place.body(place.function)
        for child in ast_inner(node):
            if plain_method and child.get("kind") == "ParmVarDecl":
                for part in ast_inner(child):
                    self._visit(part, inner, own)
                continue
            self._visit(child, inner, own)

    def _field(self, spelled: str) -> None:
        if _indirect(spelled):
            return
        head, *arguments = re.split(r"[<(]", spelled, maxsplit=1)
        self.stored |= self._leaves.intersection(_WORD.findall(head))
        for text in arguments:
            self._note(text, "")

    def _spellings(self, node: dict[str, Any], own: str) -> None:
        for key in ("type", "argType", "typeArg"):
            if isinstance(value := node.get(key), dict):
                for spelled in value.values():
                    if isinstance(spelled, str):
                        self._note(spelled, own)
        for base in node.get("bases") or ():
            self._note(_type_text(base), own)

    def _expression(
        self, node: dict[str, Any], kind: str, place: _Place, own: str
    ) -> None:
        for key in ("name", "member"):
            if isinstance(word := node.get(key), str):
                self._note(word, own)
        for key in ("referencedDecl", "foundReferencedDecl"):
            if isinstance(target := node.get(key), dict):
                self._note(str(target.get("name") or ""), own)
                self._note(_type_text(target), own)
        for target in node.get("lookups") or ():
            self._note(str(target.get("name") or ""), own)
        # An explicit template argument is written nowhere in the expression.
        found = node.get("foundReferencedDecl") or {}
        if kind in _OPAQUE or found.get("kind") == "FunctionTemplateDecl":
            if place.member or place.function in _METHODS or not place.function:
                self.opaque_scopes.add("::".join(place.path))
            else:
                self.opaque_functions.add(place.function)


def _indirect(spelled: str) -> bool:
    """Whether a member of this type stores an address of what it names."""
    return "<" not in spelled and "(" not in spelled and spelled.rstrip()[-1:] in "*&"


def scope_entries(root: dict[str, Any]) -> list[tuple[str, str, str]]:
    """Every scope row of *root*, before any public-header filtering."""
    return _Scopes(root).entries
