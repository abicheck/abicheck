# SPDX-License-Identifier: Apache-2.0
"""Name lookup over a Clang AST for the canonical type of a written spelling.

Clang's JSON gives a function result, a member or a variable only as the text
that the header wrote. :class:`ScopeIndex` answers which declaration a name in
that text means ([basic.lookup]): from the innermost scope outward, through
inline namespaces, using-declarations, using-directives and base classes, and
only declarations before the use.

Every doubt raises :class:`Unproven`: a name that two declarations could mean,
a name that is also a variable or a function, a base that does not resolve. A
caller then records no canonical type.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .ast_inner import ast_inner

__all__ = ["Entity", "Scope", "ScopeIndex", "Unproven"]

_TRANSPARENT = frozenset({"TranslationUnitDecl", "LinkageSpecDecl", "ExportDecl"})
_RECORDS = frozenset({"CXXRecordDecl", "RecordDecl"})
_ALIASES = frozenset({"TypedefDecl", "TypeAliasDecl"})
_VALUES = frozenset(
    {
        "FunctionDecl",
        "FunctionTemplateDecl",
        "VarDecl",
        "VarTemplateDecl",
        "FieldDecl",
        "CXXMethodDecl",
        "ConceptDecl",
    }
)
_KINDS = {
    **dict.fromkeys(_RECORDS, "record"),
    **dict.fromkeys(_ALIASES, "alias"),
    "EnumDecl": "enum",
    "ClassTemplateDecl": "template",
    "TypeAliasTemplateDecl": "alias-template",
}
_LAST = 1 << 62


class Unproven(Exception):
    """The AST does not prove which type a spelling names."""


@dataclass(eq=False)
class Entity:
    """One namespace, type or template; every redeclaration of it included."""

    kind: str
    name: str
    scope: Scope
    position: int
    node: dict[str, Any]
    #: The members, for a namespace, a defined class or an enumeration.
    members: Scope | None = None
    #: The declarations of a template, which can each add a default argument.
    declarations: list[dict[str, Any]] = field(default_factory=list)
    #: A class template's specializations, by declaration ID.
    specializations: dict[str, dict[str, Any] | None] = field(default_factory=dict)


@dataclass(eq=False)
class Scope:
    #: The canonical text before a member's name, or ``None`` for a scope that
    #: gives its members no name another translation unit can state.
    path: str | None
    parent: Scope | None
    names: dict[str, Entity] = field(default_factory=dict)
    #: name -> ``(position, target declaration ID)`` of its using-declarations.
    imports: dict[str, list[tuple[int, str]]] = field(default_factory=dict)
    values: dict[str, int] = field(default_factory=dict)
    enumerators: dict[str, int | None] = field(default_factory=dict)
    inline: list[Scope] = field(default_factory=list)
    directives: list[tuple[int, str]] = field(default_factory=list)
    base_spellings: list[str] = field(default_factory=list)
    #: The position of the class itself: what its bases can see.
    position: int = 0


def _names_itself(alias: dict[str, Any], entity: Entity) -> bool:
    """``typedef struct T T;``: another name for nothing."""
    children = ast_inner(alias)
    while len(children) == 1 and isinstance(children[0], dict):
        if children[0].get("kind") in ("RecordType", "EnumType"):
            target = children[0].get("decl") or {}
            return bool(target.get("name") == entity.name)
        if children[0].get("kind") != "ElaboratedType":
            return False
        children = ast_inner(children[0])
    return False


class ScopeIndex:
    """The scopes of one translation unit, without any function body."""

    def __init__(
        self,
        root: dict[str, Any],
        base_scope: Callable[[str, Scope, int], Scope],
    ) -> None:
        self.root = Scope("", None)
        self.entities: dict[str, Entity] = {}
        #: Specialization declaration ID -> its template and full node.
        self.specializations: dict[str, tuple[Entity, dict[str, Any]]] = {}
        #: Declaration ID -> the scope that holds it, and its position there.
        self.places: dict[str, tuple[Scope, int]] = {}
        #: Declaration ID of a class or namespace -> its members.
        self.scopes: dict[str, Scope] = {}
        self._base_scope = base_scope
        self._position = 0
        self.walk(root, self.root)

    def release(self) -> None:
        """Let the tree go. Scopes and entities point at each other, so only
        the cycle collector frees them, and with them what they hold."""
        for entity in self.entities.values():
            entity.node = {}
            entity.declarations.clear()
            entity.specializations.clear()
        self.specializations.clear()
        del self._base_scope  # it can hold this index

    # -- index

    def walk(self, node: dict[str, Any], scope: Scope) -> None:
        for child in ast_inner(node):
            if not isinstance(child, dict):
                continue
            kind = child.get("kind")
            if kind in _TRANSPARENT:
                self.walk(child, scope)
                continue
            if child.get("isImplicit") and kind not in (
                "UsingShadowDecl",
                "UsingDirectiveDecl",
            ):
                continue
            self._position += 1
            if isinstance(decl_id := child.get("id"), str):
                self.places[decl_id] = scope, self._position
            self._declare(child, str(kind), scope)

    def _declare(self, node: dict[str, Any], kind: str, scope: Scope) -> None:
        name = node.get("name")
        if kind == "NamespaceDecl":
            self._namespace(node, name, scope)
        elif kind == "UsingDirectiveDecl":
            target = (node.get("nominatedNamespace") or {}).get("id")
            scope.directives.append((self._position, str(target)))
        elif kind == "UsingShadowDecl":
            target = node.get("target") or {}
            if leaf := target.get("name"):
                scope.imports.setdefault(leaf, []).append(
                    (self._position, str(target.get("id")))
                )
        elif kind == "ClassTemplateSpecializationDecl":
            self._explicit_specialization(node, scope)
        elif not isinstance(name, str) or not name:
            if kind == "EnumDecl":
                self._enumerators(node, scope)
            elif kind in _RECORDS and any(
                isinstance(c, dict) and c.get("name") for c in ast_inner(node)
            ):
                # A member of an unnamed union is found in the enclosing class.
                scope.values.update(
                    (c["name"], self._position)
                    for c in ast_inner(node)
                    if isinstance(c, dict) and c.get("name")
                )
        elif kind == "NamespaceAliasDecl":
            target = (node.get("aliasedNamespace") or {}).get("id")
            scope.imports.setdefault(name, []).append((self._position, str(target)))
        elif kind in _KINDS:
            self._type(node, kind, name, scope)
        elif kind in _VALUES:
            scope.values.setdefault(name, self._position)

    def _namespace(self, node: dict[str, Any], name: Any, scope: Scope) -> None:
        key = name if isinstance(name, str) and name else "(anonymous)"
        entity = scope.names.get(key)
        if entity is None or entity.kind != "namespace":
            path = f"{scope.path}{name}::" if name and scope.path is not None else None
            entity = Entity(
                "namespace", key, scope, self._position, node, Scope(path, scope)
            )
            scope.names[key] = entity
        assert entity.members is not None
        if (node.get("isInline") or not name) and entity.members not in scope.inline:
            scope.inline.append(entity.members)
        self._identify(node, entity)
        self.scopes[str(node.get("id"))] = entity.members
        self.walk(node, entity.members)

    def _identify(self, node: dict[str, Any], entity: Entity) -> None:
        if isinstance(decl_id := node.get("id"), str):
            self.entities[decl_id] = entity

    def _type(self, node: dict[str, Any], kind: str, name: str, scope: Scope) -> None:
        owner = node.get("parentDeclContextId")
        if isinstance(owner, str):
            # A friend or an out-of-line definition belongs to another scope.
            known = self.scopes.get(owner)
            if known is None:
                return
            scope = known
        entity = scope.names.get(name)
        if entity is None or entity.kind != _KINDS[kind]:
            if entity is not None:
                if kind in _ALIASES and _names_itself(node, entity):
                    return
                scope.values[name] = 0  # ``typedef struct T *T;``: two meanings
            entity = Entity(_KINDS[kind], name, scope, self._position, node)
            scope.names[name] = entity
        self._identify(node, entity)
        if kind == "EnumDecl":
            members = entity.members or Scope(f"{scope.path}{name}::", scope)
            entity.members = members
            self._enumerators(node, members)
            if "scopedEnumTag" not in node:
                scope.enumerators.update(members.enumerators)
        elif kind in _RECORDS and node.get("completeDefinition") is True:
            entity.node = node
            path = None if scope.path is None else f"{scope.path}{name}::"
            entity.members = self.class_scope(node, path, scope, self._position)
        elif kind == "ClassTemplateDecl":
            entity.declarations.append(node)
            for child in ast_inner(node):
                if (
                    isinstance(child, dict)
                    and child.get("kind") == "ClassTemplateSpecializationDecl"
                ):
                    self._specialization(child, entity)
        elif kind == "TypeAliasTemplateDecl":
            entity.declarations.append(node)

    def class_scope(
        self, node: dict[str, Any], path: str | None, parent: Scope, position: int
    ) -> Scope:
        members = Scope(path, parent, position=position)
        members.base_spellings = [
            str((base.get("type") or {}).get("qualType") or "")
            for base in node.get("bases") or ()
            if isinstance(base, dict)
        ]
        self.scopes[str(node.get("id"))] = members
        self.walk(node, members)
        return members

    def _specialization(self, node: dict[str, Any], template: Entity) -> None:
        decl_id = str(node.get("id"))
        if any(
            isinstance(c, dict) and c.get("kind") == "TemplateArgument"
            for c in ast_inner(node)
        ):
            template.specializations[decl_id] = node
            self.specializations[decl_id] = (template, node)
        else:
            template.specializations.setdefault(decl_id, None)

    def _explicit_specialization(self, node: dict[str, Any], scope: Scope) -> None:
        owner = node.get("parentDeclContextId")
        if isinstance(owner, str):
            if owner not in self.scopes:
                return
            scope = self.scopes[owner]
        template = scope.names.get(str(node.get("name")))
        if template is not None and template.kind == "template":
            self._specialization(node, template)

    def _enumerators(self, node: dict[str, Any], scope: Scope) -> None:
        value: int | None = -1
        for child in ast_inner(node):
            if not isinstance(child, dict) or child.get("kind") != "EnumConstantDecl":
                continue
            written = [
                c
                for c in ast_inner(child)
                if isinstance(c, dict) and not str(c.get("kind")).endswith("Attr")
            ]
            if written:
                text = str(written[0].get("value", ""))
                value = int(text) if text.lstrip("-").isdigit() else None
            elif value is not None:
                value += 1
            scope.enumerators[str(child.get("name"))] = value

    # -- lookup

    def qualified(self, name: str, scope: Scope) -> Entity:
        """What *name* means as a member of *scope*."""
        found = self._visible(name, scope, _LAST)
        if len(found) != 1:
            raise Unproven
        return next(iter(found))

    def unqualified(self, name: str, scope: Scope, position: int) -> Entity:
        """What *name* means where *scope* uses it at *position*."""
        current: Scope | None = scope
        while current is not None:
            found = self._visible(name, current, position)
            if len(found) > 1:
                raise Unproven
            if found:
                entity = next(iter(found))
                self._check_outer(name, entity, current, position)
                return entity
            current = current.parent
        raise Unproven

    def _check_outer(
        self, name: str, entity: Entity, scope: Scope, position: int
    ) -> None:
        """A directive's names count as members of an outer namespace, where
        another declaration of the name can hide them or compete with them."""
        if not scope.directives or name in scope.names or name in scope.imports:
            return
        outer = scope.parent
        while outer is not None:
            if self._visible(name, outer, position) - {entity}:
                raise Unproven
            outer = outer.parent

    def _visible(
        self,
        name: str,
        scope: Scope,
        position: int,
        seen: frozenset[int] = frozenset(),
    ) -> set[Entity]:
        if id(scope) in seen:
            return set()
        if scope.values.get(name, _LAST) < position:
            raise Unproven
        seen |= {id(scope)}
        found: set[Entity] = set()
        if (own := scope.names.get(name)) is not None and own.position < position:
            found.add(own)
        for at, target in scope.imports.get(name, ()):
            if at < position:
                found.add(self._target(target))
        for inner in scope.inline:
            found |= self._visible(name, inner, position, seen)
        if found:
            return found
        for at, target in scope.directives:
            if at < position:
                nominated = self.scopes.get(target)
                if nominated is None:
                    raise Unproven
                found |= self._visible(name, nominated, position, seen)
        for base in scope.base_spellings:
            if scope.parent is None:
                raise Unproven
            members = self._base_scope(base, scope.parent, scope.position)
            found |= self._visible(name, members, _LAST, seen)
        return found

    def _target(self, decl_id: str) -> Entity:
        entity = self.entities.get(decl_id)
        if entity is None:
            raise Unproven
        return entity

    def enumerator(self, name: str, scope: Scope) -> int | None:
        """The value of an enumerator that *scope* declares."""
        if name in scope.enumerators:
            return scope.enumerators[name]
        for inner in scope.inline:
            if (value := self.enumerator(name, inner)) is not None:
                return value
        return None
