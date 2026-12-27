# SPDX-License-Identifier: Apache-2.0
"""What a name spelled without an inline namespace denotes.

``n::S`` finds ``n::v1::S`` while ``v1`` is inline. A release can take the name
away (``v1`` is no longer inline), give it to another declaration (``v2`` is
inline now) or to two of them (both are). Every declaration keeps its symbol,
so only a lookup on each side shows it (``scope_lookup``).

A name that went to another declaration keeps its callers only when the two
are declared alike (``declaration_equality``).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping
from typing import TYPE_CHECKING, Any

from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.surface_facts import is_binary_exported
from .declaration_equality import (
    renamer,
    same_class_rows,
    same_enum,
    same_function,
    same_record,
    same_variable,
)
from .reexported_names import reexported_names
from .scope_lookup import Entity, ScopeLookup, join_scope
from .scope_names import finding

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from ..model.change import Change

__all__ = [
    "RenamedTypes",
    "drop_renamed_slots",
    "short_name_changes",
]

_SLOT_KINDS = frozenset(
    {
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.FUNC_RETURN_CHANGED,
        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
        ChangeKind.UNION_FIELD_TYPE_CHANGED,
    }
)


class _Names:
    """The names of one scope, looked up in both releases."""

    def __init__(self, old: ScopeLookup, new: ScopeLookup) -> None:
        self.old, self.new = old, new
        self.tables = old.snap.cxx_source_names, new.snap.cxx_source_names
        self._moved = renamer(reexported_names(new.snap))
        self.lost: dict[str, list[str]] = {}
        self.retargeted: dict[str, tuple[Entity, Entity]] = {}
        self.gained: dict[str, list[str]] = {}
        self._seen: set[tuple[str, str]] = set()

    def _spell_old(self, text: str) -> str:
        """An old name as the caller writes it, or as the new headers name
        what moved and kept it."""
        return self._moved(self.old.spell(text))

    def _still(self, entity: Entity) -> bool:
        """Whether *entity* itself is still declared; its removal is another
        detector's finding."""
        if entity.kind == "function":
            return entity.declared.mangled in self.new.snap.function_map
        scope, _, leaf = entity.name.rpartition("::")
        return any(
            e[:3] == entity[:3] for e in self.new.names.get(scope, {}).get(leaf, ())
        )

    def compare(self, before: str, after: str, leaves: Iterable[str]) -> None:
        """Reads each of *leaves* in *before* on the old side and in *after*
        on the new one."""
        for leaf in sorted(leaves):
            was = [e for e in self.old.find(before, leaf) if self._still(e)]
            now = self.new.find(after, leaf)
            if not was:
                continue
            name = join_scope(before, leaf)
            # A class and a function can share a name; a call finds the function.
            if was[0].kind == "function" and any(e.kind == "function" for e in now):
                self._overloads(name, was, now)
            elif not now:
                self.lost.setdefault(before, []).append(name)
            elif len({e.name for e in now}) > len({e.name for e in was}):
                self.lost.setdefault(before, []).append(name)
            else:
                self._pair(name, was[0], now[0])

    def _pair(self, name: str, was: Entity, now: Entity) -> None:
        if was[:2] == now[:2]:
            return
        if was.kind == now.kind == "namespace":
            if (was.name, now.name) not in self._seen:
                self._seen.add((was.name, now.name))
                self.compare(was.name, now.name, self.old.names.get(was.name, {}))
            return
        if not self.alike(was, now):
            self.retargeted[name] = (was, now)

    def _overloads(self, name: str, was: list[Entity], now: list[Entity]) -> None:
        offered: dict[str, list[Entity]] = {}
        for entity in now:
            if entity.kind == "function":
                offered.setdefault(entity.signature, []).append(entity)
        known = {e.signature for e in was}
        symbols = {e.declared.mangled for es in offered.values() for e in es}
        for entity in was:
            if entity.kind != "function":
                continue
            if entity.declared.mangled in symbols and (
                len(offered.get(entity.signature, [entity])) == 1
            ):
                continue
            found = offered.get(entity.signature, [])
            if len(found) != 1:
                scope = name.rpartition("::")[0]
                self.lost.setdefault(scope, []).append(name + entity.signature)
            elif found[0].name != entity.name and not self.alike(entity, found[0]):
                self.retargeted[name + entity.signature] = (entity, found[0])
        gained = [
            f"{e.name}{e.signature}"
            for signature, entities in sorted(offered.items())
            if signature not in known
            for e in entities
            if not any(
                e.name == f"{space}::{name.rpartition('::')[2]}"
                for space in {w.name.rpartition("::")[0] for w in was}
            )
        ]
        if gained:
            self.gained[name] = gained

    def alike(self, was: Entity, now: Entity) -> bool:
        """Whether *now* is proved to serve every use of *was*."""
        if was.kind != now.kind:
            return False
        spell_old, spell_new = self._spell_old, self.new.spell
        if was.kind == "function":
            return same_function(
                was.declared, now.declared, self.tables, spell_old, spell_new
            )
        if was.kind == "class":
            return self._classes(was, now)
        if was.kind == "enumeration":
            return same_enum(was.declared, now.declared)
        if was.kind == "enumerator":
            return bool(was.declared.value == now.declared.value)
        if was.kind == "variable":
            return same_variable(was.declared, now.declared, spell_old, spell_new)
        if was.kind == "alias":
            return bool(spell_old(was.declared) == spell_new(now.declared))
        if was.kind == "template":
            return {f: spell_old(v) for f, v in was.declared.items()} == {
                f: spell_new(v) for f, v in now.declared.items()
            }
        return False

    def _classes(self, was: Entity, now: Entity) -> bool:
        old, new = self.old, self.new
        spell_old, spell_new = self._spell_old, self.new.spell
        if not same_record(
            was.declared, now.declared, spell_old, spell_new, measured=False
        ) or not same_class_rows(
            old.snap, new.snap, was.name, now.name, spell_old, spell_new
        ):
            return False
        offered = new.members.get(now.name, {})
        return all(
            (peer := offered.get(spell_old(key))) is not None
            and same_function(
                member.declared, peer.declared, self.tables, spell_old, spell_new
            )
            for key, member in old.members.get(was.name, {}).items()
        )


def _without_vtable(entity: Entity) -> bool:
    """Whether *entity* is known to have no virtual function."""
    if entity.kind != "class":
        return True
    fact = entity.declared.vtable_fact
    return fact is not None and fact.is_present and not fact.value


class RenamedTypes:
    """The types that kept the name a caller writes and are declared alike.

    Such a type fills every slot its predecessor filled, a class with virtual
    functions excepted: the library compares the type information of the two."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self._snapshots = old, new
        self._names: _Names | None = None
        self._known: dict[tuple[str, str], bool] = {}

    @property
    def modelled(self) -> bool:
        return all(
            keys.SCOPES_MODELLED in (snap.cxx_source_names or {})
            for snap in self._snapshots
        )

    def alike(self, before: str, after: str) -> bool:
        if not self.modelled:
            return False
        pair = before, after
        if pair not in self._known:
            self._known[pair] = self._compare(before, after)
        return self._known[pair]

    def respelled(self, before: str, after: str) -> bool:
        """Whether only inline namespaces tell the two names apart."""
        if not self.modelled:
            return False
        names = self._lookup()
        return names.old.spell(before) == names.new.spell(after)

    def one_type(self, before: str, after: str) -> bool:
        """Whether a slot of type *before* that becomes *after* keeps its type:
        a rename, or a class that enters or leaves an inline namespace. Users
        write the same name for it, and a slot that is compared is in no
        symbol. CastXML also spells the namespace only for a class that has a
        member function. Where one release has both classes, the short name went
        from one to the other."""
        return self.alike(before, after) or (
            self.respelled(before, after)
            and not any(
                {before, after} <= lookup.classes.keys() for lookup in self.lookups()
            )
        )

    def lookups(self) -> tuple[ScopeLookup, ScopeLookup]:
        names = self._lookup()
        return names.old, names.new

    def _lookup(self) -> _Names:
        if self._names is None:
            old, new = self._snapshots
            self._names = _Names(ScopeLookup(old), ScopeLookup(new))
        return self._names

    def _compare(self, before: str, after: str) -> bool:
        names = self._lookup()
        scope, _, leaf = names.old.spell(before).rpartition("::")
        was = [e for e in names.old.find(scope, leaf) if e.name == before]
        now = names.new.find(scope, leaf)
        return (
            len(was) == len(now) == 1
            and now[0].name == after
            and _without_vtable(was[0])
            and names.alike(was[0], now[0])
        )


def drop_renamed_slots(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes* without the slots whose type only moved to another scope: its
    old name still names it, and the two are declared alike."""
    slots = [c for c in changes if c.kind in _SLOT_KINDS and c.old_value]
    names = reexported_names(new) if slots else {}
    if not names:
        return changes
    renamed = RenamedTypes(old, new)
    alike = {a: b for a, b in names.items() if renamed.alike(a, b)}
    spell = renamer(alike)
    same = {id(c) for c in slots if spell(c.old_value or "") == c.new_value}
    return [c for c in changes if id(c) not in same]


def _layout(entity: Entity) -> Any:
    record = entity.declared
    if entity.kind != "class":
        return entity.kind, record
    return (
        record.size_bits,
        record.alignment_bits,
        [(f.name, f.type, f.offset_bits) for f in record.fields],
    )


def _slots(
    old: ScopeLookup, new: ScopeLookup
) -> Iterator[tuple[ChangeKind, str, str, Any, Any]]:
    """The type slots both releases hold in one place: ``(kind, owner's
    scope, symbol, before, after)``."""
    for scope, members in old.members.items():
        for key, was in members.items():
            now = new.members.get(scope, {}).get(key)
            if now is not None and all(
                is_binary_exported(e.declared) for e in (was, now)
            ):
                yield (
                    ChangeKind.FUNC_RETURN_CHANGED,
                    scope,
                    was.declared.mangled,
                    (
                        was.declared.return_type,
                        was.declared.return_type_identities_fact,
                    ),
                    (
                        now.declared.return_type,
                        now.declared.return_type_identities_fact,
                    ),
                )
    for symbol, function in old.snap.function_map.items():
        peer = new.snap.function_map.get(symbol)
        # A C++ symbol spells its parameters, so they are the same there.
        if peer is None or symbol.startswith("_Z"):
            continue
        for p, q in zip(function.params, peer.params):
            yield (
                ChangeKind.FUNC_PARAMS_CHANGED,
                function.name.rpartition("::")[0],
                symbol,
                (p.type, p.type_identities_fact),
                (q.type, q.type_identities_fact),
            )
        yield (
            ChangeKind.FUNC_RETURN_CHANGED,
            function.name.rpartition("::")[0],
            symbol,
            (function.return_type, function.return_type_identities_fact),
            (peer.return_type, peer.return_type_identities_fact),
        )
    for name, record in old.classes.items():
        fields = {f.name: f for f in getattr(new.classes.get(name), "fields", ())}
        for f in record.fields:
            if (kept := fields.get(f.name)) is not None:
                yield (
                    ChangeKind.TYPE_FIELD_TYPE_CHANGED,
                    name.rpartition("::")[0],
                    record.name,
                    (f.type, f.type_identities_fact),
                    (kept.type, kept.type_identities_fact),
                )


def _spelled(*names: str) -> re.Pattern[str]:
    """Any of *names* as a whole name in the text of a type."""
    return re.compile(rf"(?<!\w)(?<!::)(?:{'|'.join(map(re.escape, names))})(?!\w)")


def _boundary_changes(
    old: ScopeLookup, new: ScopeLookup, retargeted: Mapping[str, tuple[Entity, Entity]]
) -> Iterator[Change]:
    """Declarations both releases share that hold a type of another layout
    under the name that went to it.

    CastXML resolves each slot and ``type_identities`` compares the answers;
    the spelling, read from the scope that wrote it, is all clang gives."""
    moved = {
        name: pair
        for name, pair in retargeted.items()
        if pair[0].kind in {"class", "enumeration", "alias"}
        and _layout(pair[0]) != _layout(pair[1])
    }
    if not moved:
        return
    # A name in full, and with it the short form its own scope may write.
    spellings = {
        name: (_spelled(name), _spelled(name, name.rpartition("::")[2]))
        for name in moved
    }
    seen = set()
    for kind, scope, symbol, (before, known), (after, resolved) in _slots(old, new):
        answers = [f.value for f in (known, resolved) if f is not None and f.is_present]
        if len(answers) == 2 and all(answers) and answers[0] != answers[1]:
            continue
        for name, (was, now) in moved.items():
            parent = name.rpartition("::")[0]
            home = was.name.rpartition("::")[0]
            inside = f"{scope}::".startswith(f"{home}::")
            within = not parent or f"{scope}::".startswith(f"{parent}::")
            spelled = spellings[name][within and not inside]
            if (
                spelled.search(before)
                and spelled.search(after)
                and (kind, symbol) not in seen
            ):
                seen.add((kind, symbol))
                yield finding(
                    kind,
                    symbol,
                    f"{symbol} holds {name}, which is {now.name} now and was "
                    f"{was.name}: the two are laid out differently",
                    spelled.sub(was.name, before),
                    spelled.sub(now.name, after),
                )


def _split_lookup(old: ScopeLookup, new: ScopeLookup, space: str) -> list[str]:
    """What only an inline *space* offers beside its names: functions found
    through an argument of the other namespace, and templates a caller may
    specialize by the short name."""
    parent = space.rpartition("::")[0]
    kept = new.associated(parent)
    if space in kept:
        return []

    def offered(scopes: Iterable[str], leaf: str) -> bool:
        return any(leaf in new.names.get(scope, {}) for scope in scopes)

    lost = [
        f"specializations of {join_scope(parent, leaf)}"
        for leaf, entities in old.names.get(space, {}).items()
        if any(e.kind == "template" for e in entities)
        and offered([space], leaf)
        and not offered(kept, leaf)
    ]
    for scope in old.associated(space):
        for peer in old.associated(space) - {scope}:
            if space not in (scope, peer):
                continue
            # A class the caller still names, whose functions it finds there.
            classes = [
                name
                for leaf, entities in old.names.get(peer, {}).items()
                if any(e.kind in {"class", "enumeration", "template"} for e in entities)
                and (name := join_scope(peer, leaf))
                in {e.name for e in new.find(parent, leaf)}
            ]
            found = new.associated(peer)
            for leaf, entities in old.names.get(scope, {}).items():
                if offered([scope], leaf) and not offered(found, leaf):
                    lost += [
                        f"{e.name}{e.signature}, found through its argument"
                        for e in entities
                        if _takes_one(e, classes, old)
                    ]
    return lost


def _takes_one(function: Entity, classes: list[str], old: ScopeLookup) -> bool:
    """Whether an argument of one of *classes* can reach *function*."""
    if function.kind == "template":
        rows = function.declared.get(keys.TEMPLATE_FUNCTION, "")
        return bool(classes) and "type-param" in rows
    return function.kind == "function" and any(
        renamer({spelled: ""})(function.signature) != function.signature
        for name in classes
        for spelled in (name, old.spell(name))
    )


def short_name_changes(old: AbiSnapshot, new: AbiSnapshot) -> Iterator[Change]:
    tables = [snap.cxx_source_names or {} for snap in (old, new)]
    if any(keys.SCOPES_MODELLED not in table for table in tables):
        return
    if keys.family_rows(tables[0], keys.INLINE_NAMESPACE) == keys.family_rows(
        tables[1], keys.INLINE_NAMESPACE
    ):
        return
    before, after = ScopeLookup(old), ScopeLookup(new)
    names = _Names(before, after)
    for parent in sorted({n.rpartition("::")[0] for n in before.inline | after.inline}):
        names.compare(parent, parent, before.leaves(parent) | after.leaves(parent))
    for namespace in sorted(before.inline - after.inline):
        if extra := _split_lookup(before, after, namespace):
            parent = namespace.rpartition("::")[0]
            names.lost.setdefault(parent, []).extend(extra)
    for scope, lost in sorted(names.lost.items()):
        listed = ", ".join(sorted(set(lost)))
        yield finding(
            ChangeKind.USING_DECLARATION_REMOVED,
            scope or lost[0],
            f"{scope or 'The global namespace'} no longer offers {listed}: its "
            "inline namespaces changed",
            listed,
            None,
        )
    for name, (was, now) in sorted(names.retargeted.items()):
        yield finding(
            ChangeKind.USING_DECLARATION_REMOVED,
            name,
            f"{name} no longer names {was.name}: the inline namespaces now give "
            f"the name to {now.name}, which is declared differently",
            was.name,
            now.name,
        )
    yield from _boundary_changes(before, after, names.retargeted)
    for name, gained in sorted(names.gained.items()):
        yield finding(
            ChangeKind.OVERLOAD_ADDED,
            name,
            f"{name} gained the overloads {', '.join(gained)} through an inline "
            "namespace: a call can select one of them",
            None,
            ", ".join(gained),
        )
