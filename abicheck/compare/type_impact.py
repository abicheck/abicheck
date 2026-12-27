# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""Which exported symbols reach a changed type, and through what.

A signature spells the types it takes and returns. A caller depends on a type's
layout through more than that spelling: a typedef that names it (``foo_t`` for
``struct foo``), a base class, the class a method belongs to (``this``), a field
several records deep, or an exported object of the type. A finding with none of those symbols listed reads, to a
consumer-scoped comparison, as one the consumer cannot be affected by.

:class:`TypeImpact` holds the declarations of one snapshot as a graph whose
edges run from a type to everything built out of it, and answers the question
by walking it: a changed type affects the symbols that name it plus those of
every record or typedef that contains it. The edges are the ones
``policy/public_surface_closure`` follows in the other direction.

A name that several declarations share is resolved by the scope it is written
in, or by the identity the compiler recorded for the slot. When neither
settles it every candidate is kept, so an affected symbol is never lost. A
candidate the identity rules out is no candidate, also when the type it does
name was not recorded.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from functools import partial

from ..demangle import demangle_batch, strip_signature
from ..diff_cxx_rules import owner_of_name
from ..model import AbiSnapshot, Function, Param, RecordType, TypeField, Variable
from ..model.aggregate_spelling import unnamed_member_spellings
from ..model.availability import FactStatus
from ..model.change import Change
from ..model.execution_cache import memoized
from ..model.mangled_name import itanium_scope_components_with_template_positions
from ..model.qualified_name_split import split_top_level_scopes
from ..model.resolved_type import (
    RETURN_SLOT,
    TYPEDEF_SLOT,
    VARIABLE_SLOT,
    parameter_slot,
    slot_key,
    spells_unnamed_record,
)
from ..model.special_member_identity import split_demangled_signature
from ..model.surface_facts import present_identities
from ..model.synthetic_key import is_synthetic_ctor_key
from ..model.type_identifiers import IDENT_RE, TYPE_NOISE
from .finding_redundancy import root_type_name
from .public_surface import exported_surface
from .type_symbol_disambiguation import function_scope, record_scope

#: The qualifiers of the type itself, which a parameter's type leaves out.
_OWN_CV = re.compile(r"(?: const| volatile)+$")

__all__ = ["TypeImpact", "add_indirect_users", "changed_type_namer"]


@memoized(maxsize=65536)
def _compact(text: str) -> str:
    return "".join(text.split())


def _template_id(text: str, start: int, end: int) -> str:
    """The balanced ``name<...>`` whose name is ``text[start:end]``."""
    depth = 0
    for at in range(end, len(text)):
        depth += (text[at] == "<") - (text[at] == ">")
        if not depth:
            return text[start : at + 1]
    return text[start:]


def _tails(name: str) -> Iterable[str]:
    """*name* and each ``::``-suffix of it, outside template arguments."""
    yield name
    depth = 0
    for at, ch in enumerate(name):
        depth += (ch == "<") - (ch == ">")
        if not depth and name[at : at + 2] == "::":
            yield name[at + 2 :]


def _may_name(name: str, identity: str) -> bool:
    """Whether a type of the same leaf as *identity* can be that type: the
    scopes agree, but for inline or unnamed ones that a side leaves out."""
    a, b = split_top_level_scopes(name), split_top_level_scopes(identity)
    if a[-1:] != b[-1:]:
        return True  # An alias or another part of the spelling.
    shorter, longer = sorted((a, b), key=len)
    rest = iter(longer)
    return all(part in rest for part in shorter)


#: A written type and the identities the compiler gave it.
_Slot = tuple[str, tuple[str, ...]]


def _slot(entry: Param | TypeField | Variable) -> _Slot:
    fact = entry.type_identities_fact
    return entry.type, () if fact is None else present_identities(fact)


def _bases(record: RecordType) -> Iterable[str]:
    for fact in (record.bases_fact, record.virtual_bases_fact):
        if fact is not None and fact.status is FactStatus.PRESENT:
            yield from fact.value or ()


def _no_scope() -> tuple[str, ...]:
    return ()


class TypeImpact:
    """The types of *snap* (and *labels*) and the symbols that reach each."""

    def __init__(
        self,
        snap: AbiSnapshot,
        functions: Mapping[str, Function],
        labels: Iterable[str] = (),
        new: AbiSnapshot | None = None,
    ) -> None:
        self._names: list[str] = []
        self._by_tail: dict[str, list[int]] = {}
        #: template name -> its specializations
        self._templates: dict[str, list[int]] = {}
        #: node -> the nodes built out of it
        self._users: list[set[int]] = []
        #: The nodes that are typedefs: one may share the leaf of its target.
        self._aliases: set[int] = set()
        #: node -> bit set of the symbols that name it
        self._direct: list[int] = []
        self._symbols: list[tuple[str, str]] = []
        self._candidates_of: dict[str, tuple[tuple[int, ...], ...]] = {}
        self._reach: dict[int, int] = {}
        self._of_owner: dict[str, set[int]] = {}

        declarations = snap.declarations
        records = [
            (self._add(rec.qualified_name or rec.name, rec.name), rec)
            for rec in declarations.types
        ]
        for enum in declarations.enums:
            self._add(enum.qualified_name or enum.name, enum.name)
        named = {**declarations.typedefs, **declarations.typedefs_qualified}
        aliases = [(self._add(key), key) for key in sorted(named) if named[key]]
        self._aliases.update(node for node, _ in aliases)
        for label in labels:
            # A type a detector named but *snap* records no declaration of.
            if _compact(label) not in self._by_tail:
                self._add(label)
        for node, rec in records:
            scope = partial(record_scope, rec)
            slots: dict[_Slot, None] = dict.fromkeys(map(_slot, rec.fields))
            slots.update(((base, ()), None) for base in _bases(rec))
            for spelling, identities in slots:
                for part in self._nodes(spelling, scope, identities):
                    self._users[part].add(node)
        for node, key in aliases:
            for part in self._nodes(named[key], partial(_enclosing, key), ()):
                self._users[part].add(node)
        for node, rec in records:
            for spelling in unnamed_member_spellings(rec):
                for part in self._nodes(spelling, partial(record_scope, rec), ()):
                    self._users[part].add(node)
        self._types = snap.resolved_slot_types or {}
        for fn in functions.values():
            scope = partial(function_scope, fn.name, fn.mangled)
            returned = fn.return_type_identities_fact
            result = (
                fn.return_type,
                () if returned is None else present_identities(returned),
            )
            reached: set[int] = set()
            slots_of = [(RETURN_SLOT, result)]
            slots_of += [(parameter_slot(i), _slot(p)) for i, p in enumerate(fn.params)]
            for at, (spelling, identities) in slots_of:
                nodes = self._nodes(spelling, scope, identities)
                reached |= self._confirmed(nodes, slot_key(at, fn.mangled), spelling)
            if not fn.is_static:
                # ``this``: a member function reads and writes its own class.
                reached |= self._owner(fn)
            self._add_symbol((fn.name, fn.mangled), reached)
        exports, variables = exported_surface(snap, new)
        for mangled, var in variables.items():
            spelling, identities = _slot(var)
            self._add_symbol(
                (var.name, mangled),
                self._confirmed(
                    self._nodes(
                        spelling, partial(function_scope, var.name, mangled), identities
                    ),
                    slot_key(VARIABLE_SLOT, mangled),
                    spelling,
                ),
            )

        self._add_undeclared_members(
            sorted(exports - {mangled for _, mangled in self._symbols})
        )

    def _add_undeclared_members(self, exports: list[str]) -> None:
        """Exported members of a recorded class that no declaration names.

        castxml leaves out the mangled name of a constructor and the members of
        an explicitly instantiated template, and debug info names one of a
        constructor's exported variants. The export's own encoding carries the
        class and the parameter types.
        """
        members = []
        for symbol in exports:
            parsed = itanium_scope_components_with_template_positions(symbol)
            if parsed is None or len(parsed[0]) < 2:
                continue
            at = len(parsed[0]) - 2
            # A specialization's component (``BoxIiE``) needs the demangled name.
            if at in parsed[1] or parsed[0][at] in self._by_tail:
                members.append(symbol)
        demangled = demangle_batch(members) if members else {}
        for symbol in members:
            text = demangled.get(symbol)
            if not text:
                continue
            owner = "::".join(split_top_level_scopes(strip_signature(text))[:-1])
            if not (own := self._recorded(owner)):
                continue
            reached = set(own)
            signature = split_demangled_signature(text)
            for param in signature[1] if signature else ():
                reached |= self._nodes(param, _no_scope, ())
            self._add_symbol((symbol, symbol), reached)

    def _recorded(self, name: str) -> list[int]:
        """The nodes whose own name, or one ``::``-tail of it, is *name*."""
        return self._by_tail.get(_compact(name), [])

    def _add(self, name: str, short: str = "") -> int:
        node = len(self._names)
        name = _compact(name)
        self._names.append(name)
        self._users.append(set())
        self._direct.append(0)
        for tail in {*_tails(name), _compact(short)} - {""}:
            self._by_tail.setdefault(tail, []).append(node)
            if "<" in tail:
                head = tail[: tail.index("<")]
                self._templates.setdefault(head, []).append(node)
        return node

    def _owner(self, fn: Function) -> set[int]:
        """The class *fn* is a member of; a namespace names no node."""
        owner = owner_of_name(fn.name, fn.mangled)
        if owner is None:
            return set()
        parsed = itanium_scope_components_with_template_positions(fn.mangled)
        if parsed and len(parsed[0]) - 2 in parsed[1]:
            owner = "::".join(function_scope(fn.name, fn.mangled))
        if owner not in self._of_owner:
            self._of_owner[owner] = self._nodes(owner, _no_scope, ())
        return self._of_owner[owner]

    def _add_symbol(self, names: tuple[str, str], nodes: Iterable[int]) -> None:
        bit = 1 << len(self._symbols)
        self._symbols.append(names)
        for node in nodes:
            self._direct[node] |= bit

    def _candidates(self, spelling: str) -> tuple[tuple[int, ...], ...]:
        """For each type name in *spelling*, the nodes it may stand for."""
        out: list[list[int]] = []
        text = _compact(spelling) if "<" in spelling else spelling
        for match in IDENT_RE.finditer(text):
            token = match.group(0)
            if token in TYPE_NOISE:
                continue
            if text[match.end() : match.end() + 1] == "<":
                # An argument written through an alias does not match the
                # specialization's own name: any instance may be the one meant.
                hit = self._by_tail.get(_template_id(text, match.start(), match.end()))
                out.append(hit or self._templates.get(token, []))
                continue
            hit = self._by_tail.get(token) or self._templates.get(token)
            if hit is None and "::" in token:
                # A namespace alias (``x::T``) is not recorded; the leaf is.
                hit = self._by_tail.get(token.rsplit("::", 1)[-1])
            out.append(hit or [])
        found = tuple(tuple(hit) for hit in out if hit)
        self._candidates_of[spelling] = found
        return found

    def _nodes(
        self,
        spelling: str | None,
        scope: Callable[[], tuple[str, ...]],
        identities: tuple[str, ...],
    ) -> set[int]:
        """The types a slot spelled *spelling* inside *scope* names."""
        if not spelling:
            return set()
        resolved = {_compact(identity) for identity in identities}
        exact = {
            node
            for identity in resolved
            for node in self._by_tail.get(identity, ())
            if self._names[node] == identity
        }
        out = set(exact)
        named = self._candidates_of.get(spelling)
        if named is None:
            named = self._candidates(spelling)
        for candidates in named:
            if resolved and not exact:
                candidates = tuple(
                    node
                    for node in candidates
                    if node in self._aliases
                    or any(_may_name(self._names[node], one) for one in resolved)
                )
            if len(candidates) > 1:
                if exact.intersection(candidates):
                    continue
                candidates = self._in_scope(candidates, spelling, scope())
            out.update(candidates)
        return out

    def _confirmed(self, nodes: set[int], key: str, spelling: str | None) -> set[int]:
        """*nodes* with the types the compiler resolved the slot *key* to, and
        without an alias of the same name that stands for another type: a scope
        cannot tell a ``late::T`` that is declared after its use."""
        text = self._types.get(key)
        if text is None or "<" in f"{spelling}{text}" or spells_unnamed_record(text):
            return nodes
        named = {
            node
            for match in IDENT_RE.finditer(text)
            for node in self._by_tail.get(match[0], ())
            if self._names[node] == match[0]
        }
        return named | {n for n in nodes if not self._names_another(n, text)}

    def _names_another(self, node: int, text: str) -> bool:
        if node not in self._aliases:
            return False
        target = self._types.get(slot_key(TYPEDEF_SLOT, self._names[node]))
        if target is None or target.endswith(("]", "&")):
            return False  # Decay and reference collapsing rewrite these.
        return _OWN_CV.sub("", target) not in text

    def _in_scope(
        self, candidates: tuple[int, ...], spelling: str, scope: tuple[str, ...]
    ) -> tuple[int, ...]:
        """The *candidates* unqualified lookup finds from *scope*, else all."""
        tokens = {m.group(0) for m in IDENT_RE.finditer(spelling)}
        for depth in range(len(scope), -1, -1):
            prefix = "".join(_compact(s) + "::" for s in scope[:depth])
            names = {prefix + token for token in tokens}
            found = tuple(n for n in candidates if self._names[n] in names)
            if found:
                return found
        return candidates

    def symbols_for(self, label: str) -> set[tuple[str, str]]:
        """``(name, linker name)`` of every symbol that reaches type *label*."""
        nodes = self._by_tail.get(_compact(label), ())
        bits = 0
        for node in nodes:
            bits |= self._reached_by(node)
        out = set()
        while bits:
            low = bits & -bits
            out.add(self._symbols[low.bit_length() - 1])
            bits ^= low
        return out

    def _reached_by(self, root: int) -> int:
        """Bit set of the symbols reaching *root*, one walk per strongly
        connected component (Tarjan), so shared containers are read once."""
        if root in self._reach:
            return self._reach[root]
        order: dict[int, int] = {root: 0}
        low = {root: 0}
        stack = [root]
        work = [(root, iter(self._users[root]))]
        while work:
            node, users = work[-1]
            for user in users:
                if user in self._reach:
                    continue
                if user not in order:
                    order[user] = low[user] = len(order)
                    stack.append(user)
                    work.append((user, iter(self._users[user])))
                    break
                low[node] = min(low[node], order[user])
            else:
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[node])
                if low[node] == order[node]:
                    component = [stack.pop()]
                    while component[-1] != node:
                        component.append(stack.pop())
                    bits = 0
                    for member in component:
                        bits |= self._direct[member]
                        for user in self._users[member]:
                            bits |= self._reach.get(user, 0)
                    self._reach.update(dict.fromkeys(component, bits))
        return self._reach[root]


@memoized(maxsize=4096)
def _enclosing(name: str) -> tuple[str, ...]:
    return tuple(split_top_level_scopes(name)[:-1])


#: ``_ZTV``/``_ZTT``/``_ZTI``/``_ZTS`` demangle to ``vtable for ns::T`` etc.
_CLASS_ARTIFACTS = ("_ZTV", "_ZTT", "_ZTI", "_ZTS")


def changed_type_namer(
    changes: Iterable[Change], *snapshots: AbiSnapshot | None
) -> Callable[[Change], str]:
    """The type a finding is about, as a name one of *snapshots* declares.

    Detectors label a member's finding ``ns::T::member`` on some paths and
    ``ns::T`` on others, and a finding about class metadata with the metadata's
    own symbol. The declared types decide which part of the label is the type.
    """
    known: set[str] = set()
    for snap in snapshots:
        if snap is None:
            continue
        declared = snap.declarations
        for rec in declared.types:
            known.update((rec.name, rec.qualified_name or rec.name))
        for enum in declared.enums:
            known.update((enum.name, enum.qualified_name or enum.name))
        known.update(declared.typedefs, declared.typedefs_qualified)
    artifacts = demangle_batch(
        sorted({c.symbol for c in changes if c.symbol.startswith(_CLASS_ARTIFACTS)})
    )

    def name(change: Change) -> str:
        label = root_type_name(change)
        demangled = artifacts.get(change.symbol)
        if demangled and " for " in demangled:
            return demangled.split(" for ", 1)[1]
        if label not in known:
            for other in (change.symbol, "::".join(_enclosing(change.symbol))):
                if other in known:
                    return other
        return label

    return name


def add_indirect_users(
    affected_types: Iterable[str],
    old: AbiSnapshot,
    new: AbiSnapshot | None,
    functions: Mapping[str, Function],
    names: Mapping[str, set[str]],
    linker_names: Mapping[str, set[str]],
) -> None:
    """Add to *names*/*linker_names*, per affected type, every symbol of *old*
    that reaches the type."""
    labels = sorted(affected_types)
    impact = TypeImpact(old, functions, labels, new)
    for label in labels:
        for name, mangled in impact.symbols_for(label):
            names[label].add(name)
            linker_names[label].add(mangled)
        # A placeholder key is not a linker name; the exports behind it were
        # read from the export table.
        linker_names[label].difference_update(
            {k for k in linker_names[label] if is_synthetic_ctor_key(k)}
        )
