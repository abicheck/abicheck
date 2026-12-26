# SPDX-License-Identifier: Apache-2.0
"""Which declarations a qualified name finds in one release.

The lookup of [namespace.qual]: a scope's own names, those of its inline
namespaces and its using-declarations, and where none of these answers the
namespaces its using-directives nominate.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, NamedTuple

from ..model import source_name_table as keys
from ..model.unnamed_enums import is_unnamed_enumerator

if TYPE_CHECKING:
    from ..model import AbiSnapshot

__all__ = ["Entity", "ScopeLookup", "join_scope"]

_TEMPLATE_FAMILIES = (
    keys.TEMPLATE_CLASS,
    keys.TEMPLATE_FUNCTION,
    keys.TEMPLATE_ALIAS,
    keys.TEMPLATE_PARAMETERS,
    keys.TEMPLATE_SPECIALIZATIONS,
    keys.TEMPLATE_MEMBERS,
    keys.TEMPLATE_VARIABLE,
)


class Entity(NamedTuple):
    """One declaration a lookup finds."""

    kind: str
    #: Its qualified name, every namespace included.
    name: str
    #: The parameters of a function as its symbol spells them, else ``""``.
    signature: str = ""
    #: The record that describes it; ``None`` when no record does.
    declared: Any = None


def join_scope(scope: str, leaf: str) -> str:
    return f"{scope}::{leaf}" if scope else leaf


class ScopeLookup:
    """The namespaces of one snapshot, as qualified lookup sees them."""

    def __init__(self, snap: AbiSnapshot) -> None:
        self.snap = snap
        table = snap.cxx_source_names or {}
        self.inline = frozenset(keys.family_rows(table, keys.INLINE_NAMESPACE))
        #: Reads a name as a caller of this release writes it.
        self.spell = keys.without_inline_namespaces(self.inline)
        self.using = keys.family_rows(table, keys.USING)
        self.names: dict[str, dict[str, list[Entity]]] = {}
        decls = snap.declarations
        self.classes = {t.qualified_name or t.name: t for t in decls.types}
        for name, record in self.classes.items():
            self._add(Entity("class", name, "", record))
        bindings = snap.enum_using_bindings or {}
        for enum in decls.enums:
            name = self._home(enum.qualified_name or enum.name, bindings)
            scope = name.rpartition("::")[0]
            if is_unnamed_enumerator(enum) and enum.members:
                # A namespace binds the enumerators of an enumeration without
                # a name, and nothing for the enumeration.
                bound = join_scope(scope, enum.members[0].name)
                scope = self._home(bound, bindings).rpartition("::")[0]
                name = join_scope(scope, enum.name.rpartition("::")[2])
            self._add(Entity("enumeration", name, "", enum))
            if not enum.is_scoped:
                for member in enum.members:
                    self._add(
                        Entity("enumerator", join_scope(scope, member.name), "", member)
                    )
        for name, target in decls.typedefs_qualified.items():
            self._add(Entity("alias", self._home(name, bindings), "", target))
        for family in _TEMPLATE_FAMILIES:
            for name, value in keys.family_rows(table, family).items():
                self._template(name, family, value)
        for name, target in keys.family_rows(table, keys.NAMESPACE_ALIAS).items():
            scope, _, leaf = name.rpartition("::")
            self.names.setdefault(scope, {}).setdefault(leaf, []).append(
                Entity("namespace", target)
            )
        self._functions()
        self._bound(bindings)
        for scope in list(self.names):
            while scope and scope not in self.classes:
                parent, _, leaf = scope.rpartition("::")
                known = self.names.setdefault(parent, {}).setdefault(leaf, [])
                if not any(e.kind == "namespace" for e in known):
                    known.append(Entity("namespace", scope))
                scope = parent
        self.directives: dict[str, set[str]] = {}
        for row in keys.family_rows(table, keys.USING_DIRECTIVE):
            scope, _, target = row.partition(" ")
            scope = "" if scope == "::" else scope
            self.directives.setdefault(scope, set()).add(self._nominated(scope, target))

    def _home(self, name: str, bindings: Mapping[str, Mapping[str, str] | None]) -> str:
        """*name* with the inline namespace CastXML leaves out of the name of
        an enumeration or a typedef."""
        scope, _, leaf = name.rpartition("::")
        holders = [
            space
            for space in self._inline_set(scope)
            if leaf in (bindings.get(space) or {})
        ]
        return join_scope(holders[0], leaf) if len(holders) == 1 else name

    def _add(self, entity: Entity) -> None:
        scope, _, leaf = entity.name.rpartition("::")
        self.names.setdefault(scope, {}).setdefault(leaf, []).append(entity)

    def _template(self, name: str, family: str, value: str) -> None:
        scope, _, leaf = name.rpartition("::")
        found = self.names.setdefault(scope, {}).setdefault(leaf, [])
        rows = next((e.declared for e in found if e.kind == "template"), None)
        if rows is None:
            rows = {}
            found.append(Entity("template", name, "", rows))
        rows[family] = value

    def _functions(self) -> None:
        from ..demangle import demangle_batch

        decls = self.snap.declarations
        spelled = demangle_batch(
            [
                symbol
                for symbol in (
                    *(f.mangled for f in decls.functions),
                    *(v.mangled for v in decls.variables),
                )
                if symbol.startswith("_Z")
            ]
        )
        #: The functions of each scope, members included, by their own names.
        self.members: dict[str, dict[str, Entity]] = {}
        for function in decls.functions:
            full = spelled.get(function.mangled)
            if full is None:
                continue
            head, paren, params = full.partition("(")
            if head.endswith("operator"):
                call, paren, params = params.partition("(")
                head = f"{head}({call}"
            if "<" in head.partition("operator")[0]:
                continue  # an instance of a template, compared as its pattern
            entity = Entity("function", head, self.spell(f"{paren}{params}"), function)
            scope, _, leaf = head.rpartition("::")
            self.members.setdefault(scope, {})[leaf + entity.signature] = entity
            if scope not in self.classes:
                self._add(entity)
        for variable in decls.variables:
            name = spelled.get(variable.mangled, variable.name)
            if name.rpartition("::")[0] not in self.classes:
                self._add(Entity("variable", name, "", variable))

    def _bound(self, bindings: Mapping[str, Mapping[str, str] | None]) -> None:
        """The names a namespace declares that nothing above describes."""
        for scope, declared in bindings.items():
            if not declared or scope in self.classes or "" in declared:
                continue
            for leaf, imported in declared.items():
                if imported or join_scope(scope, leaf) in self.using:
                    continue
                if leaf not in self.names.get(scope, {}):
                    self._add(Entity("declaration", join_scope(scope, leaf)))

    def _nominated(self, scope: str, target: str) -> str:
        while True:
            if (name := join_scope(scope, target)) in self.names or not scope:
                return name
            scope = scope.rpartition("::")[0]

    def _inline_set(self, scope: str) -> list[str]:
        """*scope* and the inline namespaces in it, transitively."""
        spaces = [scope]
        for space in spaces:
            spaces += [n for n in self.inline if n.rpartition("::")[0] == space]
        return spaces

    def find(
        self, scope: str, leaf: str, seen: frozenset[str] = frozenset()
    ) -> list[Entity]:
        spaces = self._inline_set(scope)
        found: dict[tuple[str, str, str], Entity] = {}
        for space in spaces:
            entities = list(self.names.get(space, {}).get(leaf, ()))
            for member in keys.decode_members(self.using.get(join_scope(space, leaf))):
                entities += self._targets(member, seen)
            found |= {entity[:3]: entity for entity in entities}
        if not found:
            seen |= {*spaces}
            for space in spaces:
                for target in self.directives.get(space, ()):
                    if target not in seen:
                        found |= {
                            entity[:3]: entity
                            for entity in self.find(target, leaf, seen)
                        }
        return list(found.values())

    def alias(self, scope: str, name: str) -> str | None:
        """The type that the one alias *name* finds from inside *scope* stands
        for, or ``None`` when it finds anything else."""
        qualifier, _, leaf = "::".join(filter(None, name.split("::"))).rpartition("::")
        while True:
            space = join_scope(scope, qualifier) if qualifier else scope
            space = self._aliased(space)
            if found := self.find(space, leaf):
                break
            if not scope:
                return None
            scope = scope.rpartition("::")[0]
        if len(found) != 1 or found[0].kind != "alias":
            return None
        return str(found[0].declared)

    def _aliased(self, space: str) -> str:
        """*space*, or the namespace it is another name of."""
        parent, _, leaf = space.rpartition("::")
        entities = self.names.get(parent, {}).get(leaf, ())
        targets = {e.name for e in entities if e.kind == "namespace"}
        return targets.pop() if len(targets) == 1 else space

    def _targets(self, member: keys.Member, seen: frozenset[str]) -> list[Entity]:
        kind, owner, leaf, *_ = member
        if owner in seen:
            return []
        found = [
            e
            for e in self.find(owner, leaf, seen | {owner})
            if (e.kind == "function") == (kind == "function")
        ]
        return found or [Entity("declaration", join_scope(owner, leaf), member[3])]

    def leaves(self, scope: str) -> set[str]:
        """The names *scope* offers through its inline namespaces."""
        return {
            leaf
            for space in self._inline_set(scope)
            if space != scope
            for leaf in self.names.get(space, {})
        }

    def associated(self, space: str) -> frozenset[str]:
        """The inline namespace set *space* belongs to ([basic.lookup.argdep])."""
        while space in self.inline:
            space = space.rpartition("::")[0]
        return frozenset(self._inline_set(space))
