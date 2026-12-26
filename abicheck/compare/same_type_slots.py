# SPDX-License-Identifier: Apache-2.0
"""The one decision whether a declaration slot still has the same type.

Detectors compare written spellings. ``L`` and ``n::L``, ``uint8_t *`` and
``unsigned char *``, or an alias and its target are different texts for one
type, while ``A::T`` and ``B::T`` can be one text for two. A producer that
resolved every name records the type itself
(``AbiSnapshot.resolved_slot_types``), and this module reads both answers:

* :func:`drop_same_type_respellings` removes a retype finding whose slots
  resolve to equal types on both sides;
* :func:`resolved_change` gives the two types of a slot that kept its spelling
  and changed its type.

A slot either side could not resolve keeps whatever the spelling comparison
said about it.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from itertools import chain

from ..diff_helpers import unplaced_unnamed
from ..model import AbiSnapshot, Function, Param
from ..model.abi_fundamental import AbiFundamental
from ..model.aggregate_spelling import aggregate_type_spellings
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import EmbeddedAggregate
from ..model.execution_cache import memoized_property
from ..model.resolved_declarator import declared_spelling
from ..model.resolved_type import (
    FIELD_SLOT,
    RETURN_SLOT,
    TYPEDEF_SLOT,
    VARIABLE_SLOT,
    parameter_slot,
    slot_key,
    typedef_of_slot,
)
from ..model.source_name_table import NAMESPACE_TYPES, decode_strings, family_rows
from ..model.synthetic_key import synthetic_ctor_owner
from ..name_classification import canonicalize_type_name
from .embedded_aggregates import shape_changes
from .parameter_order import reordered
from .template_default_uses import completed_slot_types
from .unnamed_layout import (
    canonical_record_text,
    keeps_member_layout,
    tells_a_break,
    type_at,
)

__all__ = [
    "ResolvedSlots",
    "drop_same_type_respellings",
    "same_alias_target",
    "written_alias",
]

_FUNCTION_KINDS = frozenset(
    {
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
        ChangeKind.PARAM_POINTER_LEVEL_CHANGED,
        ChangeKind.TEMPLATE_PARAM_TYPE_CHANGED,
    }
)
_RETURN_KINDS = frozenset(
    {
        ChangeKind.FUNC_RETURN_CHANGED,
        ChangeKind.RETURN_POINTER_LEVEL_CHANGED,
        ChangeKind.TEMPLATE_RETURN_TYPE_CHANGED,
    }
)
_FIELD_KINDS = frozenset(
    {
        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
        ChangeKind.UNION_FIELD_TYPE_CHANGED,
        ChangeKind.STRUCT_FIELD_TYPE_CHANGED,
    }
)
_KINDS = (
    _FUNCTION_KINDS
    | _RETURN_KINDS
    | _FIELD_KINDS
    | {ChangeKind.VAR_TYPE_CHANGED, ChangeKind.TYPEDEF_BASE_CHANGED}
)
#: Words a written type carries that its resolved text leaves out. The operand
#: ``false`` says the same as no ``noexcept`` at all.
_UNRESOLVED_WORDS = re.compile(
    r"\bnoexcept\b(?!\s*\(\s*(?:false|0)\s*\))|\b(?:restrict|__restrict|_Atomic)\b"
)
#: The outermost bound of an array that ends its record.
_OPEN_BOUND = re.compile(r"(?<=[^\]])\[0\](?=(?:\[\d+\])*$)")
_IDENTIFIER = re.compile(r"[A-Za-z_]\w*")
_QUALIFIED = re.compile(r"(?<![\w:])[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*")


def _written(spelling: str) -> str:
    """*spelling* without the place of a type that has no name in it."""
    return canonicalize_type_name(unplaced_unnamed(spelling))


def _extra_words(spelling: str) -> list[tuple[str, int]]:
    """Each such word with the number of parentheses around it: ``noexcept`` of
    a function and ``noexcept`` of its callback parameter are two types."""
    found = []
    for match in _UNRESOLVED_WORDS.finditer(spelling):
        before = spelling[: match.start()]
        depth = before.count("(") - before.count(")")
        found.append((match[0].strip("_"), depth))
    return sorted(found)


def _in_words(param: Param) -> str:
    """*param*'s type with the words its alias hides, where the front end told
    them. CastXML's own type of a callable leaves ``noexcept`` out. The type of
    a callable can still name an alias inside; that of a member pointer is
    resolved all the way, so it is asked first."""
    return (
        param.resolved_member_pointer_reference
        or param.resolved_member_pointer_type
        or param.resolved_callable_type
        or param.type
    )


#: Kinds that two detectors report for one changed slot.
_TOLD_ONCE = frozenset(
    {ChangeKind.FUNC_PARAMS_CHANGED, ChangeKind.TYPEDEF_BASE_CHANGED}
)
#: A finding's old and new value.
_Pair = tuple[str | None, str | None]
#: Each written type with the formats that its slots record.
_Written = dict[str, set[AbiFundamental]]


def _types_written(side: AbiSnapshot) -> _Written:
    found: _Written = {}
    names = side.declarations
    slots = chain(
        ((f.return_type, f.return_type_abi_fact) for f in names.functions),
        ((p.type, p.type_abi_fact) for f in names.functions for p in f.params),
        ((v.type, v.type_abi_fact) for v in names.variables),
        ((f.type, f.type_abi_fact) for t in names.types for f in t.fields),
        ((t, None) for t in names.typedefs.values()),
        ((t, None) for t in names.typedefs_qualified.values()),
    )
    for written, fact in slots:
        formats = found.setdefault(written, set())
        if fact is not None and fact.value is not None:
            formats.add(fact.value)
    return found


class ResolvedSlots:
    """Both sides' resolved slot types."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self.old: Mapping[str, str]
        self.new: Mapping[str, str]
        self.old, self.new = completed_slot_types(old, new)
        self._sides = (old, new)
        #: Two producers may write one type two ways, so only one producer's
        #: texts prove a difference.
        self.one_producer = (
            old.from_headers == new.from_headers
            and old.ast_producer == new.ast_producer
        )

    @memoized_property
    def functions(self) -> tuple[dict[str, Function], dict[str, Function]]:
        old, new = (
            {f.mangled or f.name: f for f in side.declarations.functions}
            for side in self._sides
        )
        return old, new

    @memoized_property
    def _written_types(self) -> tuple[_Written, _Written]:
        """Every type each side's declarations write, with its format where a
        slot of that type records one."""
        old, new = (_types_written(side) for side in self._sides)
        return old, new

    def _are_types(self, before: str, after: str) -> bool:
        """Whether *before* and *after* are types their sides write, in one
        format. A finding about the format of a ``long double`` or the kind of a
        lambda's call operator states what the resolved type leaves out. One name
        can stand for two types of a side, so only no format in common tells."""
        old, new = self._written_types
        if before not in old or after not in new:
            return False
        formats = old[before], new[after]
        return not all(formats) or not formats[0].isdisjoint(formats[1])

    def pairs_two_versions(self, symbol: str) -> bool:
        """Whether *symbol* is CastXML's key of a constructor whose class is
        ``a::v1::S`` on one side and ``a::v2::S`` on the other. The key leaves
        the inline namespace out, and neither class's own constructor changed."""
        owner = synthetic_ctor_owner(symbol)
        return owner is not None and not self._one_type(owner, owner)

    def retargeted(self, key: str) -> bool:
        """Whether the alias of typedef slot *key* names another type.

        ``typedef S *P;`` still names ``a::S *`` when another inline namespace
        offers that ``S``. The slots written through ``P`` have the finding
        then, since it is only built code that tells the two apart."""
        before, after = self.old.get(key), self.new.get(key)
        return (
            before is not None
            and after is not None
            and not self._one_type(before, after)
            and self._comparable(before, 0) != self._comparable(after, 1)
        )

    @memoized_property
    def changed_aliases(self) -> frozenset[str]:
        """Bare names of the aliases that no longer name the same type."""
        return frozenset(
            alias.rpartition("::")[2]
            for key in self.old.keys() & self.new.keys()
            if (alias := typedef_of_slot(key)) is not None and self.retargeted(key)
        )

    @memoized_property
    def _inline_namespaces(self) -> tuple[list[str], list[str]]:
        """Each side's inline namespaces, a nested one before its own scope."""
        old, new = (
            sorted(
                family_rows(side.cxx_source_names or {}, NAMESPACE_TYPES),
                key=len,
                reverse=True,
            )
            for side in self._sides
        )
        return old, new

    def _comparable(self, text: str, other: int) -> str:
        """*text* without the namespaces that are inline on side *other*.

        CastXML leaves out a namespace that is inline, so one type is ``a::S``
        while ``a::v1`` is inline and ``a::v1::S`` once it is not."""
        for name in self._inline_namespaces[other]:
            if name in text:
                scope, found, _ = name.rpartition("::")
                text = re.sub(rf"(?<![\w:]){re.escape(name)}::", scope + found, text)
        return text

    @memoized_property
    def _versioned(self) -> tuple[dict[str, str], dict[str, str]]:
        """Each side's types by the name without inline namespaces, where that
        name stands for one declared type only."""
        found: tuple[dict[str, str], dict[str, str]] = ({}, {})
        for side, (snapshot, spaces, names) in enumerate(
            zip(self._sides, self._inline_namespaces, found, strict=True)
        ):
            if not spaces:
                continue
            declared = snapshot.declarations
            full = {
                (t.qualified_name or t.name).partition("<")[0]
                for ts in (declared.types, declared.enums)
                for t in ts
            }
            # CastXML places a type without a mangled member in the outer scope.
            rows = family_rows(snapshot.cxx_source_names or {}, NAMESPACE_TYPES)
            listed = {
                f"{space}::{leaf}"
                for space, types in rows.items()
                for leaf in decode_strings(types)
            }
            full -= {self._comparable(name, side) for name in listed - full}
            shared = set()
            for name in full | listed:
                short = self._comparable(name, side)
                if short == name or short in full or short in names:
                    shared.add(short)
                names[short] = name
            for short in shared:
                del names[short]
        return found

    def _in_full(self, text: str, side: int) -> str:
        """*text* with the inline namespaces CastXML leaves out of a name."""
        names = self._versioned[side]
        return _QUALIFIED.sub(lambda m: names.get(m[0], m[0]), text) if names else text

    def _one_type(self, before: str, after: str) -> bool:
        """Whether two resolved texts name one type.

        The old type is still named where the new headers reach it: ``a::S`` in
        an ``a::v1`` that became inline, or an ``a::v1::S`` whose namespace no
        longer is. An ``a::v1::S`` that ``a::v2::S`` replaced is another type,
        though both are ``a::S`` to a caller."""
        full = self._in_full(before, 0), self._in_full(after, 1)
        if self._comparable(full[0], 1) == self._comparable(full[1], 1):
            return True
        if full != (before, after):
            return False
        return canonical_record_text(before) == canonical_record_text(
            after
        ) or self._comparable(before, 1) == self._comparable(after, 0)

    def same(
        self,
        key: str,
        written_old: str,
        written_new: str,
        in_words: tuple[str, str] | None = None,
        *,
        from_debug: bool = False,
    ) -> bool:
        """Whether the slot provably has one type on both sides. *in_words* are
        the written types with what their aliases hide, where that is known.
        *from_debug* texts are DWARF's, which no declaration has to write."""
        words_old, words_new = in_words or (written_old, written_new)
        before = self.old.get(key)
        return (
            before is not None
            and before == (after := self.new.get(key))
            and self._one_type(before, after)
            and (from_debug or self._are_types(written_old, written_new))
            and _extra_words(words_old) == _extra_words(words_new)
        )

    def same_inside(
        self, owner: str, path: str, written_old: str, written_new: str
    ) -> bool:
        """:meth:`same` for the member at *path* of an unnamed record, which only
        a field of the record *owner*, or the alias *owner*, has as its type."""
        field, _, rest = path.partition(".")
        key = slot_key(FIELD_SLOT, owner, field)
        if not self.known(key):
            key, rest = slot_key(TYPEDEF_SLOT, owner), path
        if not rest or not self.known(key):
            return False
        before = type_at(self.old[key], rest)
        return (
            before is not None
            and before == type_at(self.new[key], rest)
            and _extra_words(written_old) == _extra_words(written_new)
        )

    def same_alias(self, name: str, written_old: str, written_new: str) -> bool:
        """:meth:`same` for an alias, which a finding may name without its scope.
        Then every alias of that bare name has to agree."""
        key = slot_key(TYPEDEF_SLOT, name)
        keys = [key]
        if key not in self.old and "::" not in name:
            keys = [
                k
                for k in self.old.keys() | self.new.keys()
                if (typedef_of_slot(k) or "").rpartition("::")[1:] == ("::", name)
            ]
        return bool(keys) and all(self.same(k, written_old, written_new) for k in keys)

    def same_open_array(self, key: str) -> bool:
        """``T d[0]`` and ``T d[]`` both add no size and name the same storage."""
        if self.old.get(key) == self.new.get(key):
            return False
        texts = {
            None if text is None else _OPEN_BOUND.sub("[]", text)
            for text in (self.old.get(key), self.new.get(key))
        }
        return len(texts) == 1 and None not in texts

    def same_parameters(self, symbol: str) -> bool:
        pair = tuple(side.get(symbol) for side in self.functions)
        if pair[0] is None or pair[1] is None:
            return False
        before, after = pair[0].params, pair[1].params
        if (
            len(before) != len(after)
            or pair[0].is_variadic != pair[1].is_variadic
            or reordered(before, after)
            or any(
                not self.same(
                    slot_key(parameter_slot(i), symbol),
                    p.type,
                    q.type,
                    (_in_words(p), _in_words(q)),
                )
                and (
                    canonicalize_type_name(p.type) != canonicalize_type_name(q.type)
                    or self.known(slot_key(parameter_slot(i), symbol))
                )
                for i, (p, q) in enumerate(zip(before, after, strict=True))
            )
        ):
            return False
        # A finding about equal spellings was made from other evidence.
        return any(p.type != q.type for p, q in zip(before, after, strict=True))

    def hides_parameter_change(self, symbol: str) -> bool:
        """Whether a parameter kept its spelling and provably changed its type,
        so the list cannot be judged by the spellings that differ."""
        if not self.old or not self.new:
            return False
        return bool(self._hidden_changes(symbol))

    def _hidden_changes(self, symbol: str) -> list[tuple[Param, Param]]:
        before, after = (side.get(symbol) for side in self.functions)
        if before is None or after is None:
            return []
        return [
            (p, q)
            for i, (p, q) in enumerate(zip(before.params, after.params))
            if self.resolved_change((parameter_slot(i), symbol), p.type, q.type)
        ]

    def retells(self, symbol: str, told: _Pair, others: set[_Pair]) -> bool:
        """Whether *told*, both sides of a parameter change, is one of *others*
        in other words. The front end's own text of a type behind an alias says
        the most, then the resolved text, then the written one."""
        hidden = self._hidden_changes(symbol)
        if not hidden:
            return False
        lists = [side[symbol].params for side in self.functions]
        exact = tuple(", ".join(_in_words(p) for p in params) for params in lists)
        if exact in others and all(
            _in_words(p) != p.type and _in_words(p) != _in_words(q) for p, q in hidden
        ):
            return told != exact
        return told[0] == ", ".join(p.type for p in lists[0])

    def alias_change(self, name: str) -> tuple[str, str] | None:
        """:meth:`resolved_change` of the alias *name*, whose target each side
        writes."""
        written = [
            side.declarations.typedefs_qualified.get(name) for side in self._sides
        ]
        if written[0] is None or written[1] is None:
            return None
        return self.resolved_change((TYPEDEF_SLOT, name), written[0], written[1])

    def known(self, key: str) -> bool:
        return key in self.old and key in self.new

    def resolved_change(
        self, slot: tuple[str, ...], written_old: str, written_new: str
    ) -> tuple[str, str] | None:
        """Both types of a slot (:func:`slot_key`'s arguments) whose one spelling
        names two types.

        ``None`` too when an alias the spelling mentions was itself retargeted:
        that is reported once, on the alias. A slot whose unnamed record both
        sides kept the members of is :meth:`record_beyond_members`' to answer."""
        if not self.one_producer or not self.old or not self.new:
            return None
        key = slot_key(*slot)
        before, after = self.old.get(key), self.new.get(key)
        if (
            before is None
            or after is None
            or self._one_type(before, after)
            or _written(written_old) != _written(written_new)
            or not self.changed_aliases.isdisjoint(_IDENTIFIER.findall(written_old))
        ):
            return None
        if before == after:  # They differ in an inline namespace only.
            return self._in_full(before, 0), self._in_full(after, 1)
        shown = declared_spelling(before), declared_spelling(after)
        return shown if shown[0] != shown[1] else (before, after)

    def record_beyond_members(
        self,
        key: str,
        old: EmbeddedAggregate,
        new: EmbeddedAggregate,
        respelled: Callable[[str], bool] = lambda _path: False,
    ) -> tuple[str, str] | None:
        """Both types of a slot whose unnamed record changed in a way that the
        comparison of its members, *old* and *new*, does not call a break: an
        attribute that moves them, or a member's type of the same spelling.
        *respelled* says that the member at a path only got or lost a name."""
        before, after = self.old.get(key), self.new.get(key)
        if (
            not self.one_producer
            or before is None
            or after is None
            or keeps_member_layout(before, after)
            or tells_a_break(
                c
                for c in shape_changes("", old, new)
                if not respelled(c.field_name or "")
            )
            or not self.changed_aliases.isdisjoint(
                _IDENTIFIER.findall(" ".join(aggregate_type_spellings(old)))
            )
        ):
            return None
        return before, after


def _respelled(change: Change, slots: ResolvedSlots) -> bool:
    symbol = change.symbol
    before, after = change.old_value or "", change.new_value or ""
    if change.kind in _FUNCTION_KINDS:
        return slots.same_parameters(symbol)
    if change.kind in _RETURN_KINDS:
        return slots.same(slot_key(RETURN_SLOT, symbol), before, after)
    if change.kind is ChangeKind.VAR_TYPE_CHANGED:
        return slots.same(slot_key(VARIABLE_SLOT, symbol), before, after)
    if change.kind is ChangeKind.TYPEDEF_BASE_CHANGED:
        return slots.same_alias(change.qualified_name or symbol, before, after)
    owner, field = change.qualified_name or symbol, change.field_name
    if change.kind is ChangeKind.STRUCT_FIELD_TYPE_CHANGED:
        if before == after:
            return False  # one type, whose size in the debug information changed
        head, _, member = symbol.rpartition("::")
        field = field or member
        outer, _, leaf = owner.rpartition("::")
        owner = outer if leaf == member else owner or head
    if not field:
        return False
    key = slot_key(FIELD_SLOT, owner, field)
    from_debug = change.kind is ChangeKind.STRUCT_FIELD_TYPE_CHANGED
    return (
        slots.same(key, before, after, from_debug=from_debug)
        or slots.same_open_array(key)
        or slots.same_inside(owner, field, before, after)
    )


def same_alias_target(name: str, old: AbiSnapshot, new: AbiSnapshot) -> bool:
    """Whether the alias *name* provably names one type on both sides."""
    key = slot_key(TYPEDEF_SLOT, name)
    before = (old.resolved_slot_types or {}).get(key)
    return (
        before is not None
        and before == (new.resolved_slot_types or {}).get(key)
        and _extra_words(written_alias(name, old) or "")
        == _extra_words(written_alias(name, new) or "")
    )


def written_alias(name: str, snapshot: AbiSnapshot) -> str | None:
    declared = snapshot.declarations
    return declared.typedefs_qualified.get(name, declared.typedefs.get(name))


def drop_same_type_respellings(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes* without the retypes whose slots kept their type."""
    if not any(change.kind in _KINDS for change in changes):
        return changes
    if not old.resolved_slot_types or not new.resolved_slot_types:
        return changes
    slots = ResolvedSlots(old, new)
    kept = [c for c in changes if c.kind not in _KINDS or not _respelled(c, slots)]
    return _told_once(kept, slots)


def _told_once(changes: list[Change], slots: ResolvedSlots) -> list[Change]:
    """*changes* with one finding per changed parameter list and alias. The
    front end's text of a type and the resolved one come from two detectors."""
    told: dict[tuple[ChangeKind, str], set[_Pair]] = {}
    for c in changes:
        if c.kind in _TOLD_ONCE:
            told.setdefault((c.kind, c.symbol), set()).add((c.old_value, c.new_value))
    kept, seen = [], set()
    for c in changes:
        if c.kind in _TOLD_ONCE:
            pair = c.old_value, c.new_value
            key = c.kind, c.symbol, c.qualified_name, pair
            others = told[c.kind, c.symbol]
            retold = len(others) > 1 and (
                slots.retells(c.symbol, pair, others)
                if c.kind is ChangeKind.FUNC_PARAMS_CHANGED
                else pair == slots.alias_change(c.symbol)
            )
            if retold or key in seen:
                continue
            seen.add(key)
        kept.append(c)
    return kept
