# SPDX-License-Identifier: Apache-2.0
"""C++ name lookup over a Clang AST for the names a type spelling writes.

Clang's JSON prints a field, result or parameter type as text. A name in that
text is found here the way the language finds it ([basic.lookup]): through the
enclosing scopes, inline namespaces, using-declarations and -directives, and
base classes. A name that this index cannot place raises
:class:`~abicheck.model.resolved_type.Unresolved`; it is never guessed.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

from ....model.resolved_type import Unresolved
from .ast_inner import ast_inner

__all__ = ["Entity", "Scope", "TypeScopes"]

_RECORDS = frozenset(
    {
        "CXXRecordDecl",
        "RecordDecl",
        "ClassTemplateSpecializationDecl",
        "ClassTemplatePartialSpecializationDecl",
    }
)
_ALIASES = frozenset({"TypedefDecl", "TypeAliasDecl"})
_TYPES = (
    _RECORDS | _ALIASES | {"EnumDecl", "ClassTemplateDecl", "TypeAliasTemplateDecl"}
)
_TRANSPARENT = frozenset({"LinkageSpecDecl", "ExportDecl"})


class Entity:
    """One declared type name: its node and the scope that declares it."""

    __slots__ = ("kind", "node", "scope")

    def __init__(self, node: dict[str, Any], scope: Scope) -> None:
        self.node = node
        self.kind = str(node.get("kind"))
        self.scope = scope

    @property
    def is_alias(self) -> bool:
        return self.kind in _ALIASES

    @property
    def is_template(self) -> bool:
        return self.kind in ("ClassTemplateDecl", "TypeAliasTemplateDecl")


class Scope:
    """A namespace or class. All blocks of one namespace share one scope."""

    def __init__(
        self,
        parent: Scope | None,
        name: str = "",
        *,
        inline: bool = False,
        record: dict[str, Any] | None = None,
        dependent: bool = False,
    ) -> None:
        self.parent = parent
        self.name = name
        self.inline = inline
        self.record = record
        #: Inside a template pattern, where a name can mean a parameter.
        self.dependent = dependent
        self.types: dict[str, list[Entity]] = {}
        #: Functions and variables, for a type written as ``decltype(name)``.
        self.values: dict[str, list[dict[str, Any]]] = {}
        self.namespaces: dict[str, Scope] = {}
        self.usings: list[tuple[str, str]] = []  # (name, target declaration id)
        self.directives: list[str] = []  # namespace declaration ids
        self.namespace_aliases: dict[str, str] = {}

    @property
    def path(self) -> tuple[str, ...]:
        head = self.parent.path if self.parent is not None else ()
        return (*head, self.name) if self.name else head


class TypeScopes:
    def __init__(self, root: dict[str, Any]) -> None:
        self.top = Scope(None)
        #: Declaration id -> the entity it declares.
        self.by_id: dict[str, Entity] = {}
        self.namespace_ids: dict[str, Scope] = {}
        self.record_scopes: dict[str, Scope] = {}
        #: Declaration id of any other member -> its scope.
        self.member_scopes: dict[int, Scope] = {}
        #: Template path -> its concrete specializations.
        self.specializations: dict[str, list[Entity]] = {}
        #: Unnamed tag id -> the alias that names it for linkage.
        self.linkage_names: dict[str, Entity] = {}
        #: Finds the class a base specifier names. The owner replaces it with
        #: one that also reads template arguments.
        self.base_scope: Callable[[str, Scope], Scope] = self._named_base
        self._fill(root, self.top)

    def _named_base(self, spelling: str, scope: Scope) -> Scope:
        found: Entity | Scope | None = None
        for part in spelling.removeprefix("::").split("::"):
            if found is None:
                found = self.lookup(part, scope, rooted=spelling.startswith("::"))
            else:
                found = self.member(part, self.scope_of(found))
        if found is None:
            raise Unresolved
        return self.scope_of(found)

    def _fill(self, node: dict[str, Any], scope: Scope) -> None:
        stack = [(node, scope)]
        while stack:
            current, scope = stack.pop()
            for child in ast_inner(current):
                if not isinstance(child, dict):
                    continue
                if (kind := child.get("kind")) in _TRANSPARENT:
                    stack.append((child, scope))
                elif kind == "NamespaceDecl":
                    stack.append((child, self._namespace(child, scope)))
                elif kind in _TYPES:
                    stack.extend(self._type(child, scope))
                else:
                    self._other(child, str(kind), scope)

    def _namespace(self, node: dict[str, Any], scope: Scope) -> Scope:
        name = str(node.get("name") or "")
        inner = scope.namespaces.get(name)
        if inner is None:
            inner = scope.namespaces[name] = Scope(
                scope,
                name or "(anonymous namespace)",
                # The members of an unnamed namespace are found outside it.
                inline=bool(node.get("isInline")) or not name,
            )
        self.namespace_ids[str(node.get("id"))] = inner
        return inner

    def _type(
        self, node: dict[str, Any], scope: Scope
    ) -> Iterator[tuple[dict[str, Any], Scope]]:
        kind, name = str(node.get("kind")), str(node.get("name") or "")
        if node.get("isImplicit") and scope.record is not None:
            return  # the injected class name
        if kind == "ClassTemplateSpecializationDecl" and name:
            yield from self._specialization(node, name, scope)
            return
        entity = Entity(node, scope)
        self.by_id[str(node.get("id"))] = entity
        if name and kind != "ClassTemplatePartialSpecializationDecl":
            scope.types.setdefault(name, []).append(entity)
        if kind in _ALIASES:
            for child in ast_inner(node):
                owned = child.get("ownedTagDecl") if isinstance(child, dict) else None
                if isinstance(owned, dict) and not owned.get("name"):
                    self.linkage_names.setdefault(str(owned.get("id")), entity)
        elif kind == "ClassTemplateDecl":
            for child in ast_inner(node):
                if not isinstance(child, dict):
                    continue
                if child.get("kind") == "ClassTemplateSpecializationDecl":
                    yield from self._specialization(child, name, scope)
                elif child.get("kind") == "CXXRecordDecl":
                    self.by_id[str(child.get("id"))] = Entity(child, scope)
                    yield child, self._record(child, scope, True)
        elif kind == "TypeAliasTemplateDecl":
            for child in ast_inner(node):
                if isinstance(child, dict) and child.get("kind") in _ALIASES:
                    self.by_id[str(child.get("id"))] = entity
        elif kind in _RECORDS:
            partial = kind == "ClassTemplatePartialSpecializationDecl"
            yield node, self._record(node, scope, partial or scope.dependent)

    def _specialization(
        self, node: dict[str, Any], name: str, scope: Scope
    ) -> Iterator[tuple[dict[str, Any], Scope]]:
        """Clang prints a specialization in full once and by reference in each
        other place, under one id."""
        node_id = str(node.get("id"))
        known = self.by_id.get(node_id)
        if known is not None:
            if len(ast_inner(known.node)) < len(ast_inner(node)):
                known.node = node
                yield node, self._record(node, known.scope, scope.dependent)
            return
        entity = self.by_id[node_id] = Entity(node, scope)
        path = "::".join((*scope.path, name))
        self.specializations.setdefault(path, []).append(entity)
        yield node, self._record(node, scope, scope.dependent)

    def _record(self, node: dict[str, Any], scope: Scope, dependent: bool) -> Scope:
        inner = Scope(
            scope, str(node.get("name") or ""), record=node, dependent=dependent
        )
        self.record_scopes[str(node.get("id"))] = inner
        return inner

    def _other(self, node: dict[str, Any], kind: str, scope: Scope) -> None:
        if kind == "UsingShadowDecl":
            target = node.get("target")
            if isinstance(target, dict) and target.get("name"):
                scope.usings.append((str(target["name"]), str(target.get("id"))))
        elif kind == "UsingDirectiveDecl":
            named = node.get("nominatedNamespace")
            if isinstance(named, dict):
                scope.directives.append(str(named.get("id")))
        elif kind == "NamespaceAliasDecl":
            target = node.get("aliasedNamespace")
            if isinstance(target, dict):
                scope.namespace_aliases[str(node.get("name"))] = str(target.get("id"))
        elif kind == "FriendDecl":
            for child in ast_inner(node):
                if isinstance(child, dict):
                    self.member_scopes[id(child)] = scope
        else:
            self.member_scopes[id(node)] = scope
            if node.get("name") and "type" in node:
                scope.values.setdefault(str(node["name"]), []).append(node)
            elif node.get("name"):
                scope.values.setdefault(str(node["name"]), []).append({})

    # -- lookup -------------------------------------------------------------

    def lookup(
        self, name: str, scope: Scope, *, rooted: bool = False, tag: bool = False
    ) -> Entity | Scope:
        """What the unqualified *name* means in *scope*, or in the global scope
        when *rooted*. *tag*: it follows ``struct``, ``union`` or ``enum``."""
        if rooted:
            return self.member(name, self.top, tag=tag)
        current: Scope | None = scope
        while current is not None:
            matches = self._matches(name, current, set())
            if matches:
                return _one(matches, tag)
            if current.dependent:
                raise Unresolved  # may be a template parameter
            current = current.parent
        raise Unresolved

    def value(self, name: str, scope: Scope) -> dict[str, Any]:
        """The one function or variable the unqualified *name* means."""
        current: Scope | None = scope
        while current is not None:
            if current.usings or current.directives or current.dependent:
                raise Unresolved
            if any(n.inline and name in n.values for n in current.namespaces.values()):
                raise Unresolved
            found = current.values.get(name)
            if found:
                types = {
                    str((node.get("type") or {}).get("qualType")) for node in found
                }
                if len(types) != 1 or not found[0]:
                    raise Unresolved  # an overload set, or a template
                return found[0]
            if current.record is not None and current.record.get("bases"):
                raise Unresolved
            current = current.parent
        raise Unresolved

    def member(self, name: str, scope: Scope, *, tag: bool = False) -> Entity | Scope:
        """What *name* means behind ``scope::``."""
        matches = self._matches(name, scope, set())
        if not matches:
            raise Unresolved
        return _one(matches, tag)

    def scope_of(self, found: Entity | Scope) -> Scope:
        if isinstance(found, Scope):
            return found
        inner = self.record_scopes.get(str(found.node.get("id")))
        if inner is None or found.is_template:
            raise Unresolved
        return inner

    def _matches(self, name: str, scope: Scope, seen: set[int]) -> list[Entity | Scope]:
        if id(scope) in seen:
            return []
        seen.add(id(scope))
        found: list[Entity | Scope] = list(scope.types.get(name, ()))
        if scope.record is not None and scope.name == name and not found:
            injected = self.by_id.get(str(scope.record.get("id")))
            if injected is not None:
                found.append(injected)
        if name in scope.namespaces:
            found.append(scope.namespaces[name])
        if name in scope.namespace_aliases:
            target = self.namespace_ids.get(scope.namespace_aliases[name])
            if target is None:
                raise Unresolved
            found.append(target)
        for used, target_id in scope.usings:
            if used == name and target_id in self.by_id:
                found.append(self.by_id[target_id])
        for inner in scope.namespaces.values():
            if inner.inline:
                found.extend(self._matches(name, inner, seen))
        if not found:
            for namespace_id in scope.directives:
                if (target := self.namespace_ids.get(namespace_id)) is not None:
                    found.extend(self._matches(name, target, seen))
        if not found and scope.record is not None:
            for base in self._bases(scope):
                found.extend(self._matches(name, base, seen))
        return found

    def _bases(self, scope: Scope) -> Iterator[Scope]:
        assert scope.record is not None
        for base in scope.record.get("bases") or ():
            info = base.get("type") if isinstance(base, dict) else None
            spelling = info.get("qualType") if isinstance(info, dict) else None
            if not isinstance(spelling, str) or scope.dependent:
                raise Unresolved
            yield self.base_scope(spelling, scope.parent or self.top)


def _one(matches: list[Entity | Scope], tag: bool = False) -> Entity | Scope:
    """The entity all *matches* redeclare. ``typedef struct T T;`` names the tag
    either way."""
    if tag:
        matches = [m for m in matches if isinstance(m, Entity) and not m.is_alias]
        if not matches:
            raise Unresolved
    first = matches[0]
    if len(matches) == 1:
        return first
    kinds = {type(m) for m in matches}
    if kinds != {Entity}:
        raise Unresolved
    entities = [m for m in matches if isinstance(m, Entity)]
    scopes = {id(e.scope) for e in entities}
    if len(scopes) != 1:
        raise Unresolved
    tags = [e for e in entities if not e.is_alias]
    if not tags:
        texts = {str((e.node.get("type") or {}).get("qualType")) for e in entities}
        if len(texts) != 1:
            raise Unresolved
        return first
    if len({e.is_template for e in tags}) != 1 or len(tags) != len(entities):
        return _tag_with_its_alias(entities, tags)
    complete = [e for e in tags if e.node.get("completeDefinition")]
    return complete[0] if complete else tags[0]


def _tag_with_its_alias(entities: list[Entity], tags: list[Entity]) -> Entity:
    name = tags[0].node.get("name")
    for alias in (e for e in entities if e.is_alias):
        text = str((alias.node.get("type") or {}).get("qualType"))
        if text.split()[-1:] != [name] or "*" in text:
            raise Unresolved
    complete = [e for e in tags if e.node.get("completeDefinition")]
    return complete[0] if complete else tags[0]
