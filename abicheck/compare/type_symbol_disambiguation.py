# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Qualified labels for type findings whose bare name is ambiguous.

The header-AST backends store a record's or enum's *leaf* name in ``name``
(``Ctx``) and its scope separately (``qualified_name``, ``entity_id``). Type
detectors pair old/new declarations by qualified identity, so ``lib::m3::Ctx``
is diffed against ``lib::m3::Ctx`` -- but every finding they emit is labelled
with the bare ``name``. While that name is unique in the comparison the label
is unambiguous and is kept as is (it is what suppression rules, baselines and
golden reports already key on). When two or more distinct declarations share
it, the label names neither, and everything downstream that keys on the
label merges them: a change to ``lib::m3::Ctx`` was attributed to the
functions taking ``lib::m0::Ctx *`` too, and the root-type grouping that
folds derived findings picked whichever ``Ctx`` came first.

This module owns that one rule. :func:`ambiguous_type_spellings` finds the
bare names that collide across the two snapshots;
:func:`disambiguate_type_symbols` relabels a type finding whose bare symbol is
one of them with the qualified spelling of the declaration its own
``entity_id`` names. It changes nothing else: not the kind, not the verdict,
not a finding whose bare name is unique, and not one whose identity it cannot
resolve to a qualified spelling (an anonymous or function-local scope keeps
its bare label rather than receiving an invented one).

:func:`resolve_in_scope` is the companion for consumers that read type names
out of *signature spellings*, which the header backends also spell bare
(``Ctx*``): it resolves a bare ambiguous name the way C++ unqualified lookup
would from a given enclosing scope -- innermost scope outward.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from ..model import AbiSnapshot, Function
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.identity import (
    EntityId,
)
from ..model.qualified_name_split import split_top_level_scopes
from ..model.synthetic_key import (
    SYNTHETIC_CTOR_KEY_PREFIX,
    is_synthetic_ctor_key,
    is_synthetic_dtor_key,
)
from ..model.type_identifiers import IDENT_RE
from ..model.type_label import (
    TYPE_ENTITY_KINDS,
    qualified_spelling,
    qualified_type_label,
    relabelled,
)

__all__ = [
    "AmbiguousTypeNames",
    "ambiguous_type_spellings",
    "attribute_scoped_types",
    "qualified_type_label",
    "disambiguate_type_symbols",
    "qualified_spelling",
    "function_scope",
    "record_scope",
    "resolve_in_scope",
    "scoped_type_mentions",
]


@dataclass(frozen=True)
class AmbiguousTypeNames:
    """Bare type names shared by more than one declaration, with the
    qualified spelling of each declaration sharing it."""

    #: bare name -> qualified spellings of every declaration carrying it
    spellings: Mapping[str, frozenset[str]]
    #: entity identity -> its qualified spelling, for those declarations
    by_entity: Mapping[EntityId, str]

    def __bool__(self) -> bool:
        return bool(self.spellings)


def _declarations(snap: object) -> Iterable[object]:
    decls = snap.declarations  # type: ignore[attr-defined]
    yield from decls.types
    yield from decls.enums


def ambiguous_type_spellings(*snapshots: object | None) -> AmbiguousTypeNames:
    """The bare names that more than one distinct declaration carries across
    *snapshots* (``None`` entries are skipped).

    Counted across both sides together: a name unique on each side but naming
    a different declaration on each (``a::Ctx`` removed, ``b::Ctx`` added) is
    as ambiguous to a reader of the combined report as two on one side.
    Spellings come from each declaration's ``entity_id`` first and its
    ``qualified_name`` second; a declaration with neither cannot be told
    apart from its namesakes, so it never makes a name ambiguous -- the label
    stays what it was.
    """
    spellings: dict[str, set[str]] = {}
    entities: dict[EntityId, str] = {}
    for snap in snapshots:
        if snap is None:
            continue
        for decl in _declarations(snap):
            bare = getattr(decl, "name", "") or ""
            if not bare or "::" in bare:
                # A namespace-baked name (DWARF) is already its own label.
                continue
            eid = getattr(decl, "entity_id", None)
            qualified = qualified_spelling(eid) or getattr(decl, "qualified_name", None)
            if not qualified:
                continue
            spellings.setdefault(bare, set()).add(qualified)
            if eid is not None:
                entities[eid] = qualified
    ambiguous = {b: frozenset(q) for b, q in spellings.items() if len(q) > 1}
    return AmbiguousTypeNames(
        spellings=ambiguous,
        by_entity={
            e: q
            for e, q in entities.items()
            if e.leaf_name in ambiguous and q in ambiguous[e.leaf_name]
        },
    )


def _relabel(text: str, bare: str, qualified: str) -> str:
    # Whole-token occurrences only: not inside a longer identifier and not
    # already preceded by a scope (``x::Ctx`` stays as written).
    return re.sub(rf"(?<![\w:]){re.escape(bare)}(?!\w)", qualified, text)


def disambiguate_type_symbols(
    changes: Iterable[object], names: AmbiguousTypeNames
) -> int:
    """Relabel, in place, every type finding whose bare symbol is ambiguous.

    A finding qualifies when its ``entity_id`` is a type/enum/typedef identity
    *names* knows, and its symbol is that identity's bare leaf name, or the
    leaf followed by ``::member``. Its ``symbol`` and the matching tokens of
    its ``description`` are rewritten to the qualified spelling, and
    ``qualified_name`` is set. Returns how many findings were relabelled.
    """
    if not names:
        return 0
    count = 0
    for c in changes:
        eid = getattr(c, "entity_id", None)
        if eid is None or eid.kind not in TYPE_ENTITY_KINDS:
            continue
        qualified = names.by_entity.get(eid)
        if qualified is None:
            continue
        bare = eid.leaf_name
        new_symbol = relabelled(c.symbol, bare, qualified)  # type: ignore[attr-defined]
        if new_symbol is None:
            continue
        c.symbol = new_symbol  # type: ignore[attr-defined]
        if getattr(c, "qualified_name", None) is None:
            c.qualified_name = qualified  # type: ignore[attr-defined]
        description = getattr(c, "description", None)
        if description:
            c.description = _relabel(description, bare, qualified)  # type: ignore[attr-defined]
        count += 1
    return count


def resolve_in_scope(
    name: str,
    scope: Iterable[str],
    names: AmbiguousTypeNames,
    *,
    absolute: bool = False,
) -> str | None:
    """The qualified spelling C++ unqualified lookup would find for *name*
    (bare, or partially qualified like ``m0::Ctx``) from inside *scope*
    (outermost-first segments), among the declarations *names* records for
    its leaf; ``None`` when the leaf is not ambiguous or no enclosing scope
    declares it.

    Innermost scope first, then each enclosing one, ending at the global
    scope -- from ``lib::m0::Svc``, ``Ctx`` is ``lib::m0::Svc::Ctx`` if that
    exists, else ``lib::m0::Ctx``, else ``lib::Ctx``, else ``Ctx``. Using
    declarations and ADL are not modelled; a name brought in that way
    resolves to nothing rather than to a wrong declaration. An *absolute*
    name (spelled ``::m1::Ctx``) is looked up from the global scope only.
    """
    candidates = names.spellings.get(name.rsplit("::", 1)[-1])
    if not candidates:
        return None
    segments = [] if absolute else list(scope)
    for depth in range(len(segments), -1, -1):
        spelled = "::".join([*segments[:depth], name])
        if spelled in candidates:
            return spelled
    return None


def scoped_type_mentions(
    spelling: str, scope: Iterable[str], names: AmbiguousTypeNames
) -> set[str]:
    """The ambiguous declarations *spelling* (a parameter, return or field
    type) names, each resolved from *scope* by :func:`resolve_in_scope`."""
    if not names or not spelling:
        return set()
    segments = tuple(scope)
    out: set[str] = set()
    for match in IDENT_RE.finditer(spelling):
        token = match.group(0).rstrip(":")
        if token.rsplit("::", 1)[-1] not in names.spellings:
            continue
        absolute = spelling[max(match.start() - 2, 0) : match.start()] == "::"
        resolved = resolve_in_scope(token, segments, names, absolute=absolute)
        if resolved is not None:
            out.add(resolved)
    return out


def _head(qualified: str) -> str:
    depth = 0
    for i, ch in enumerate(qualified):
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth -= 1
        elif ch == "(" and depth == 0:
            return qualified[:i]
    return qualified


def function_scope(name: str, mangled: str) -> tuple[str, ...]:
    """The scope a function's signature spellings are looked up from: its
    qualified name minus the leaf (``lib::m0::Svc::run`` -> ``lib``, ``m0``,
    ``Svc``). A synthetic constructor/destructor key already names the class
    (``__abicheck_ctor__lib::m0::Ctx(...)``), which *is* the member scope.
    Empty when nothing names a scope (a C function)."""
    from .template_surface import qualified_declaration_name

    if is_synthetic_ctor_key(mangled):
        return tuple(
            split_top_level_scopes(
                _head(mangled[len(SYNTHETIC_CTOR_KEY_PREFIX) :]).strip()
            )
        )
    if is_synthetic_dtor_key(mangled):
        return tuple(split_top_level_scopes(_head(mangled[1:]).strip()))
    text = qualified_declaration_name(name, mangled) if mangled else name
    return tuple(split_top_level_scopes(_head(text).strip())[:-1])


def record_scope(decl: object) -> tuple[str, ...]:
    """The scope a record's field spellings are looked up from: the record's
    own qualified path (members see the record's own nested names first)."""
    qualified = (
        qualified_spelling(getattr(decl, "entity_id", None))
        or getattr(decl, "qualified_name", None)
        or getattr(decl, "name", "")
    )
    return tuple(split_top_level_scopes(qualified or ""))


def attribute_scoped_types(
    affected_types: set[str],
    old: AbiSnapshot,
    new: AbiSnapshot | None,
    old_pub: Mapping[str, Function],
    type_to_funcs: dict[str, set[str]],
    type_to_mangled: dict[str, set[str]],
    type_embeds: dict[str, set[str]],
) -> AmbiguousTypeNames:
    """Attribute the affected types :func:`disambiguate_type_symbols`
    labelled with a qualified spelling, by scope rather than by substring.

    ``diff_filtering``'s impact attribution matches an affected type's label
    as a substring of each signature and field spelling. The header backends
    spell those bare (``Ctx*``), so a qualified label matches nothing, and the
    bare label it replaced matched every namesake. Each bare mention is
    resolved here the way C++ lookup resolves it from the function's or the
    record's own scope instead, and recorded into the same three maps.
    """
    names = ambiguous_type_spellings(old, new)
    scoped = {k for k in affected_types if k in names.by_entity.values()}
    if not scoped:
        return names
    for func in old_pub.values():
        scope = function_scope(func.name, func.mangled)
        refs = [func.return_type, *(p.type for p in func.params)]
        for ref in refs:
            # Every ambiguous mention, not only the affected ones: an
            # ambiguous *embedding parent* is recorded qualified below, and
            # the ancestor walk reads its users from these same maps.
            for key in scoped_type_mentions(ref, scope, names):
                type_to_funcs.setdefault(key, set()).add(func.name)
                type_to_mangled.setdefault(key, set()).add(func.mangled)
    for t in old.declarations.types:
        scope = record_scope(t)
        parent = "::".join(scope) if t.name in names.spellings else t.name
        for fld in t.fields:
            for key in scoped_type_mentions(fld.type, scope, names) & scoped:
                type_embeds.setdefault(key, set()).add(parent)
    return names


def direct_value_roles(
    names: AmbiguousTypeNames,
    affected_types: set[str],
    old_pub: Mapping[str, Function],
    type_to_mangled: dict[str, set[str]],
) -> dict[str, dict[str, list[str]]]:
    # Preserve the role for direct, exact by-value signature edges. Nested and
    # indirect uses remain represented by the existing affected-symbol walk.
    roles: dict[str, dict[str, list[str]]] = {}
    for fn in old_pub.values():
        for role, spelling in [
            ("return", fn.return_type),
            *[(f"argument {i}", param.type) for i, param in enumerate(fn.params)],
        ]:
            words = spelling.split()
            while words and words[0] in {"const", "struct", "class"}:
                words.pop(0)
            name = " ".join(words)
            prefix, separator, suffix = name.partition("::")
            absolute = bool(separator) and not prefix
            if names and name.rsplit("::", 1)[-1] in names.spellings:
                name = (
                    resolve_in_scope(
                        suffix if absolute else name,
                        function_scope(fn.name, fn.mangled),
                        names,
                        absolute=absolute,
                    )
                    or name
                )
            if name in affected_types and fn.mangled in type_to_mangled.get(name, ()):
                roles.setdefault(name, {}).setdefault(fn.mangled, []).append(role)
    return roles


def _assign_affected_symbols_to_changes(
    root_type_name: Callable[[Change], str],
    roles: dict[str, dict[str, list[str]]],
    type_changes: list[Change],
    type_to_funcs: dict[str, set[str]],
    type_to_mangled: dict[str, set[str]],
    old_pub: Mapping[str, Function],
) -> None:
    """Populate Change.affected_symbols from the type-to-function mappings."""
    base_layout_kinds = {
        ChangeKind.BASE_CLASS_OFFSET_CHANGED,
        ChangeKind.BASE_CLASS_POSITION_CHANGED,
    }
    pointer_users: dict[str, set[str]] = {
        owner: set()
        for c in type_changes
        if c.kind in base_layout_kinds
        and (owner := qualified_spelling(c.entity_id) or c.qualified_name)
    }
    if pointer_users:
        for fn in old_pub.values():
            for param in fn.params:
                owner = param.member_function_pointer_owner
                if owner is not None and owner in pointer_users:
                    pointer_users[owner].update((fn.name, fn.mangled))
    for c in type_changes:
        type_name = root_type_name(c)
        c.direct_value_uses = roles.get(type_name)
        funcs = type_to_funcs.get(type_name, set())
        mangled_funcs = type_to_mangled.get(type_name, set())
        owners = (
            pointer_users.get(
                qualified_spelling(c.entity_id) or c.qualified_name or "", set()
            )
            if c.kind in base_layout_kinds
            else set()
        )
        if funcs or owners:
            # Store both demangled and mangled names for cross-format matching
            c.affected_symbols = sorted(funcs | mangled_funcs | owners)


def _collect_function_type_refs(func: Function) -> set[str]:
    """Return the set of type strings referenced in *func*'s signature."""
    out: set[str] = set()
    if func.return_type:
        out.add(func.return_type)
    for p in func.params:
        if p.type:
            out.add(p.type)
    return out
