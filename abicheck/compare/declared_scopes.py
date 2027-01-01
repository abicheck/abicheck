# SPDX-License-Identifier: Apache-2.0
"""What a qualified name of one snapshot's headers still names.

Reads the scope families of ``AbiSnapshot.cxx_source_names`` (namespace
aliases, using-declarations, using-directives, inline namespaces and aliases
of a plain type) with the declarations the snapshot records. Every name is
handled in its *transparent* spelling, without the segments that are inline
namespaces, because a caller writes it that way and CastXML records it so.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping
from typing import TYPE_CHECKING

from ..model import source_name_table as keys
from ..model.comparison_memo import comparison_memoized
from ..model.concept_constraint import split_table_key
from ..model.identity import InlineNamespace, Namespace, Record
from ..model.inline_reach import OPERATOR_SPELLINGS
from ..model.mangled_name import itanium_scope_components, msvc_scope_components
from ..model.owner_recovery import is_mangled_identity
from ..model.semantic_ir_legacy_adapter import render_display_name_or_leaf
from ..model.source_name_table import decode_strings, family_rows
from ..model.synthetic_key import is_synthetic_dtor_key, synthetic_ctor_owner
from .variable_names import qualified_variable_name

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from ..model.declarations import Function, Variable
    from ..model.entities import EnumType, RecordType

__all__ = ["ScopeLookup", "scope_lookup", "template_arguments"]

_DEPTH = 16
#: The scope parser's operator leaves, as source spells them.
_OPERATORS = {
    f"{{op:{code}}}": f"operator{written}"
    for code, written in OPERATOR_SPELLINGS.items()
}


#: The enumeration without a name in ``q::(unnamed enum at api.h:2:15)::VER``.
_UNNAMED_ENUM = re.compile(r"\((?:unnamed|anonymous)[^()]*(?:\([^()]*\)[^()]*)*\)::")


def function_name(function: Function) -> str:
    """The function's scope-qualified name without its parameters, or its
    linker symbol, which no source name equals, when its scope is unknown.

    A constructor's leaf is ``{ctor}`` and a destructor's ``{dtor}``, so both
    keep one leaf when their class is renamed. An operator is spelled as a
    using-declaration names it."""
    symbol = function.mangled
    if is_synthetic_dtor_key(symbol):
        return f"{symbol[1:]}::{{dtor}}"
    if (owner := synthetic_ctor_owner(symbol)) is not None:
        return f"{owner}::{{ctor}}"
    name = function.name.split("(", 1)[0]
    if function.is_extern_c or symbol == name:
        return name
    components = (
        itanium_scope_components(symbol)
        or msvc_scope_components(symbol)
        or _literal_operator_components(symbol, name)
    )
    if components:
        *scope, leaf = components
        if template_arguments(function):
            leaf = name
        return "::".join([*scope, _OPERATORS.get(leaf, leaf)])
    if is_mangled_identity(symbol):
        return symbol
    # A template pattern has no symbol; its key is a name.
    entity = function.entity_id
    return (render_display_name_or_leaf(entity) if entity else "") or name


def template_arguments(function: Function) -> str:
    """The arguments of an instance or explicit specialization of a function
    template, as its symbol encodes them: ``IiE`` of ``f<int>``."""
    name = function.name.split("(", 1)[0].partition("<")[0]
    components = itanium_scope_components(function.mangled)
    if function.is_extern_c or not components or not name:
        return ""
    arguments = components[-1].removeprefix(name)
    if arguments == components[-1] or arguments[:1] != "I" or arguments[-1] != "E":
        return ""
    # ``f`` instantiated is ``fIiE``, and so is a function of that name.
    return arguments if f"{len(name)}{name}{arguments}" in function.mangled else ""


def batch_member_names(function: Function) -> set[str]:
    """The spellings a rename batch can list *function* under: a prefix rename
    uses its own name, a moved scope the parser's (``T::{op:eq}``)."""
    components = itanium_scope_components(function.mangled) or (
        msvc_scope_components(function.mangled)
    )
    names = {function.name, function_name(function)}
    return names | {"::".join(components)} if components else names


def _literal_operator_components(symbol: str, name: str) -> list[str] | None:
    """The scope and leaf of ``operator""_x``, whose code ``li <source-name>``
    the scope parser does not read."""
    _, marker, suffix = name.partition('""')
    suffix = suffix.strip()
    encoded = f"{len(suffix.encode())}{suffix}"
    if not marker or symbol.count(f"li{encoded}") != 1:
        return None
    plain = symbol.replace(f"li{encoded}", encoded)
    components = itanium_scope_components(plain)
    if not components or components[-1] != suffix:
        return None
    return [*components[:-1], f'operator""{suffix}']


def _variable_name(variable: Variable) -> str:
    """The variable's scope-qualified name, or its symbol when no reader of
    the symbol could tell its scope."""
    symbol = variable.mangled
    name = qualified_variable_name(variable.entity_id, variable.name, mangled=symbol)
    if name != variable.name or not is_mangled_identity(symbol):
        return name
    return "::".join(
        itanium_scope_components(symbol) or msvc_scope_components(symbol) or [symbol]
    )


def members_of(scope: str, names: Iterable[str]) -> Iterator[str]:
    """Each of *names* inside *scope*, relative to it."""
    depth = scope.count("::") + 1
    for name in names:
        parts = name.split("::")
        if len(parts) > depth and "::".join(parts[:depth]) == scope:
            yield "::".join(parts[depth:])


class ScopeLookup:
    """Name lookup over one snapshot's public headers."""

    def __init__(
        self,
        table: Mapping[str, str],
        *,
        types: Iterable[RecordType],
        enums: Iterable[EnumType],
        functions: Iterable[Function],
        variables: Iterable[Variable],
        typedefs: Mapping[str, str],
        constants: Mapping[str, str],
        enumerator_imports: Mapping[str, Mapping[str, str] | None] | None = None,
        constraints: Mapping[str, str] | None = None,
    ) -> None:
        self.table = table
        self._inline = frozenset(family_rows(table, keys.NAMESPACE_TYPES))
        #: The names in full of the types declared in an inline namespace, for
        #: a producer that leaves the namespace out.
        self.versioned: dict[str, set[str]] = {}
        for space, declared in family_rows(table, keys.NAMESPACE_TYPES).items():
            for leaf in decode_strings(declared):
                full = f"{space}::{leaf}"
                self.versioned.setdefault(self.transparent(full), set()).add(full)
        self.types: dict[str, list[RecordType]] = {}
        self.enums: dict[str, list[EnumType]] = {}
        #: The unscoped enumerations' members, in the scope they belong to.
        self._enumerators: set[str] = set()
        self.functions: dict[str, list[Function]] = {}
        self.variables: dict[str, list[Variable]] = {}
        for record in types:
            if record.name:
                name = self.transparent(record.qualified_name or record.name)
                self.types.setdefault(name, []).append(record)
        for enum in enums:
            name = self.transparent(enum.qualified_name or enum.name)
            self.enums.setdefault(name, []).append(enum)
            if not enum.is_scoped:
                scope = name.rpartition("::")[0]
                self._enumerators.update(
                    f"{scope}::{member.name}" if scope else member.name
                    for member in enum.members
                )
        c_names: dict[str, list[str]] = {}
        for name, symbol in family_rows(table, keys.C_LINKAGE_NAME).items():
            c_names.setdefault(symbol, []).append(name)
        for function in functions:
            # A C symbol keeps no scope; its rows name the declarations.
            written = c_names.get(function.mangled) if function.is_extern_c else None
            for name in written or [function_name(function)]:
                self.functions.setdefault(self.transparent(name), []).append(function)
        for variable in variables:
            name = _variable_name(variable)
            for name in c_names.get(variable.mangled) or [name]:
                self.variables.setdefault(self.transparent(name), []).append(variable)
        self.typedefs = self._renamed(typedefs)
        self.constants = self._renamed(constants)
        rows = (
            (split_table_key(key), text) for key, text in (constraints or {}).items()
        )
        self.concepts = {
            self.transparent(name): text
            for (kind, name), text in rows
            if kind == "concept"
        }
        self.template_classes = self._renamed(family_rows(table, keys.TEMPLATE_CLASS))
        self.template_functions = self._renamed(
            family_rows(table, keys.TEMPLATE_FUNCTION)
        )
        self.template_aliases = self._renamed(family_rows(table, keys.TEMPLATE_ALIAS))
        self._offers = {
            self.transparent(name): frozenset(
                self.transparent(target) for target in decode_strings(value)
            )
            for name, value in family_rows(table, keys.SCOPE_NAME).items()
        }
        self._offer_plain_typedefs()
        self._offer_enumerators(enumerator_imports or {})
        self._namespaces = self._renamed(family_rows(table, keys.NAMESPACE_ALIAS))
        self._directives: dict[str, set[str]] = {}
        for row in family_rows(table, keys.USING_DIRECTIVE):
            scope, _, target = row.partition(" ")
            scope = self.transparent("" if scope == "::" else scope)
            self._directives.setdefault(scope, set()).add(target)

    def _offer_plain_typedefs(self) -> None:
        """Add the typedefs of a header read without a scope pass.

        CastXML writes the target by its leaf, so only a leaf that one type
        and no other typedef has is a proof."""
        by_leaf: dict[str, set[str]] = {}
        for name in (*self.types, *self.enums, *self.typedefs):
            by_leaf.setdefault(name.rpartition("::")[2], set()).add(name)
        for name, target in self.typedefs.items():
            if name not in self._offers:
                named = by_leaf.get(target.rpartition("::")[2], set()) - {name}
                if len(named) == 1:
                    self._offers[name] = frozenset(named)

    def _offer_enumerators(
        self, imports: Mapping[str, Mapping[str, str] | None]
    ) -> None:
        """Add ``using q::VER;``, whose table row names the enumeration too."""
        for scope, bindings in imports.items():
            for leaf, target in (bindings or {}).items():
                path = _UNNAMED_ENUM.sub("", target).split("::")
                for names in (path, [*path[:-2], *path[-1:]]):
                    enumerator = self.transparent("::".join(names))
                    if enumerator in self._enumerators:
                        written = self.transparent(
                            f"{scope}::{leaf}" if scope else leaf
                        )
                        self._offers[written] = frozenset({enumerator})
                        break

    def transparent(self, name: str) -> str:
        """*name* without the segments that are inline namespaces here."""
        if not self._inline or "::" not in name:
            return name
        head, bracket, arguments = name.partition("<")
        segments = head.split("::")
        kept = [
            segment
            for end, segment in enumerate(segments, 1)
            if end == len(segments) or "::".join(segments[:end]) not in self._inline
        ]
        return "::".join(kept) + bracket + arguments

    def in_inline_namespace(self, name: str) -> bool:
        return self.transparent(name) != name

    def _renamed(self, names: Mapping[str, str]) -> dict[str, str]:
        return {self.transparent(name): value for name, value in names.items()}

    def declares(self, name: str) -> bool:
        """Whether *name* is declared under exactly this transparent name."""
        return any(
            name in names
            for names in (
                self.types,
                self.enums,
                self._enumerators,
                self.functions,
                self.variables,
                self.typedefs,
                self.constants,
                self.concepts,
                self.template_classes,
                self.template_functions,
                self.template_aliases,
            )
        )

    def defines_type(self, name: str) -> bool:
        """Whether *name* is a type's own, also of ``typedef struct {} S;``."""
        return any(
            name in names for names in (self.types, self.enums, self.template_classes)
        )

    def names_type(self, name: str) -> bool:
        return any(
            name in names
            for names in (
                self.types,
                self.enums,
                self.typedefs,
                self.template_classes,
                self.template_aliases,
            )
        )

    def members(self, scope: str) -> set[str]:
        """The names declared directly in *scope*."""
        found: set[str] = set()
        for names in (
            self.types,
            self.enums,
            self._enumerators,
            self.functions,
            self.variables,
            self.typedefs,
            self.constants,
            self.concepts,
            self.template_classes,
            self.template_functions,
            self.template_aliases,
        ):
            found.update(m for m in members_of(scope, names) if "::" not in m)
        return found

    def reached(self, name: str, depth: int = 0) -> frozenset[str]:
        """The declared names a caller reaches by writing *name*.

        A directive's names are found only where the scope itself declares or
        introduces none ([namespace.qual]/2).
        """
        if depth > _DEPTH:
            return frozenset()
        scope, _, leaf = name.rpartition("::")
        found = {name} if self.declares(name) else set()
        for target in self._offers.get(name, ()):
            found |= self.reached(target, depth + 1) or {target}
        if scope:
            for other in self._scopes(scope, depth):
                found |= self.reached(self.transparent(f"{other}::{leaf}"), depth + 1)
        if not found:
            for target in self._directives.get(scope, ()):
                found |= self.reached(self.transparent(f"{target}::{leaf}"), depth + 1)
        return frozenset(found)

    def argument_lookup(self, namespace: str, leaf: str) -> frozenset[str]:
        """What an unqualified call finds when an argument's type belongs to
        *namespace*: its own declarations and using-declarations, but nothing
        through a using-directive ([basic.lookup.argdep]/4)."""
        name = f"{namespace}::{leaf}" if namespace else leaf
        found = {name} if self.declares(name) else set()
        for target in self._offers.get(name, ()):
            found |= self.reached(target) or {target}
        return frozenset(found)

    def _scopes(self, scope: str, depth: int) -> Iterator[str]:
        """The other names of the namespace or class *scope*, in full: only a
        member's name tells that the last segment is an inline namespace."""
        if alias := self._namespaces.get(scope):
            yield alias
        for target in self._offers.get(scope, ()):
            if target != scope:
                yield target
        outer, _, leaf = scope.rpartition("::")
        if outer and depth < _DEPTH:
            for other in self._scopes(outer, depth + 1):
                yield f"{other}::{leaf}"


def prefixes(scope: str) -> list[str]:
    """*scope* and each scope around it, innermost first, then the global one."""
    parts = scope.split("::") if scope else []
    return ["::".join(parts[:end]) for end in range(len(parts), -1, -1)]


def resolve_type(name: str, scope: str, side: ScopeLookup) -> str | None:
    """The type *name* means inside *scope*, by unqualified lookup."""
    for prefix in prefixes(scope):
        written = side.transparent(f"{prefix}::{name}" if prefix else name)
        reached = side.reached(written)
        # An alias left behind reaches itself and the type it names.
        for declared in (
            side.types,
            side.enums,
            side.template_classes,
            side.typedefs,
            side.template_aliases,
        ):
            if targets := [target for target in reached if target in declared]:
                return min(targets)
    return None


def scope_lookup(snapshot: AbiSnapshot) -> ScopeLookup | None:
    """The lookup of *snapshot*; ``None`` when its scopes were not modelled."""
    table = snapshot.cxx_source_names
    if table is None or keys.SCOPE_NAMES_MODELLED not in table:
        return None
    return comparison_memoized(
        "scope_lookup", snapshot, lambda: _lookup(snapshot, table)
    )


def debug_scope_lookups(
    old: AbiSnapshot, new: AbiSnapshot
) -> tuple[ScopeLookup | None, ScopeLookup | None]:
    """The lookups of two snapshots made from debug information, which tells
    an inline namespace and no other way to a name: where neither side has
    one, every name has one path and there is nothing to look up."""
    if old.from_headers or new.from_headers:
        return None, None
    before, after = _inline_namespaces(old), _inline_namespaces(new)
    if not before and not after:
        return None, None
    return _lookup(old, before), _lookup(new, after)


def _inline_namespaces(snapshot: AbiSnapshot) -> dict[str, str]:
    """The inline-namespace rows that the scopes of the types imply."""
    table = {}
    declared = snapshot.declarations
    identities = [
        *(record.entity_id for record in declared.types),
        *(enum.entity_id for enum in declared.enums),
    ]
    for identity in identities:
        path: list[str] = []
        for segment in identity.scope if identity else ():
            if not isinstance(segment, (Namespace, InlineNamespace, Record)):
                break
            path.append(segment.name)
            if isinstance(segment, InlineNamespace):
                table[keys.NAMESPACE_TYPES + "::".join(path)] = ""
    return table


def _lookup(snapshot: AbiSnapshot, table: Mapping[str, str]) -> ScopeLookup:
    return ScopeLookup(
        table,
        types=snapshot.declarations.types,
        enums=snapshot.declarations.enums,
        functions=snapshot.declarations.functions,
        variables=snapshot.declarations.variables,
        typedefs=snapshot.declarations.typedefs_qualified,
        constants=snapshot.declarations.constants,
        enumerator_imports=snapshot.enum_using_bindings,
        constraints=snapshot.cxx_concept_constraints,
    )
