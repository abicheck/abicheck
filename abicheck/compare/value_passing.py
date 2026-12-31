# SPDX-License-Identifier: Apache-2.0
"""A by-value aggregate that moves between register files at an unchanged size.

``union U { float f; }`` travels in a vector register; with an ``int`` member
added it travels in a general one. Its size and every old member's offset stay
as they were, so the layout detectors read a compatible addition, while each
caller compiled before looks for the value in the wrong register.

Where a target puts it is ``register_conventions``' and, for System V x86-64
(psABI 3.2.3, an eightbyte is SSE only when all its scalars are floating),
``record_return_convention``'s. A size that changed is a finding of its own, and
a convention either side cannot decide yields none.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace

from ..detector_registry import registry
from ..diff_helpers import make_change
from ..model import AbiSnapshot, Fact, Function, ParamKind, RecordType
from ..model.abi_fundamental import AbiFundamental
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.header_lang_mode import recorded_lang_mode
from .declined_comparisons import record_declined
from .finding_identity.ctor_dtor import iter_matched_function_pairs
from .public_surface import reconciled_function_surfaces
from .record_return_convention import (
    ARRAY_ELEMENT,
    Piece,
    member_pieces,
    return_convention,
    scalar_leaves,
)
from .register_conventions import ByUse, Rule, differ, rule_of

__all__ = ["passing_side"]

#: Eight 16-byte vectors (PowerPC ELFv2); every target passes more in memory.
_MOST_IN_REGISTERS = 1024
_Identities = Fact[tuple[str, ...]] | None


@dataclass
class _Side:
    """One library's records by identity (the ``LayoutIndex`` of the leaves)."""

    rule: Rule | ByUse | str
    records_by_name: dict[str, RecordType]
    lp64_x86_64: bool = False
    returned_by_value: frozenset[str] = frozenset()
    pointer_bits: int = 64

    def entity_for(self, _record: RecordType) -> None:
        return None

    def convention(
        self, record: RecordType, returned: bool = False
    ) -> tuple[str, ...] | None:
        leaves = scalar_leaves(record, self)
        if not leaves or not record.size_bits:
            return None
        if isinstance(self.rule, str):
            return return_convention(record.size_bits, leaves, self.pointer_bits)
        own = set() if record.is_union else {id(member) for member in record.fields}
        pieces: list[Piece] = []
        for leaf in leaves:
            found = member_pieces(leaf, self.pointer_bits) or ()
            held = "own" if id(leaf) in own and len(found) == 1 else "nested"
            held = "array" if leaf.name == ARRAY_ELEMENT else held
            pieces.extend(replace(piece, held=held) for piece in found)
        rule = self.rule
        if isinstance(rule, ByUse):
            rule = rule.result if returned else rule.argument
        return rule(record.size_bits, pieces, self._holds_union(record))

    def shape(self, record: RecordType, active: frozenset[int] = frozenset()) -> object:
        """What *record* holds and where, for telling whether that changed."""
        if id(record) in active:
            return None
        active = active | {id(record)}
        held = [*record.resolved_bases()]
        members: list[object] = [record.embedded_aggregates, record.base_offsets]
        for member in record.fields:
            members.append((member.offset_bits, member.bitfield_bits, member.type))
            ids = member.type_identities_fact
            if ids is not None and ids.is_present and "*" not in member.type:
                held.extend(ids.value or ())
        found = (self.records_by_name.get(name) for name in held)
        return members, [self.shape(r, active) for r in found if r is not None]

    def _holds_union(self, record: RecordType) -> bool:
        """Whether *record*, whose leaves are decided, is or holds a union."""
        unnamed = (record.embedded_aggregates or {}).values()
        if record.is_union or any(one.kind == "union" for one in unnamed):
            return True
        held = [*record.resolved_bases()]
        for member in record.fields:
            ids = member.type_identities_fact
            if ids is not None and ids.is_present and "*" not in member.type:
                held.extend(ids.value or ())
        found = (self.records_by_name.get(name) for name in held)
        return any(self._holds_union(r) for r in found if r is not None)


def passing_side(snap: AbiSnapshot) -> _Side | None:
    """*snap*'s records under its target's convention, ``None`` for any other."""
    rule = rule_of(snap)
    if rule is None:
        return None
    records: dict[str, RecordType] = {}
    ambiguous = set()
    for record in snap.declarations.types:
        key = record.qualified_name or record.name
        if key in records:
            ambiguous.add(key)
        records[key] = record
    for key in ambiguous:
        del records[key]
    narrow = snap.elf is not None and snap.elf.elf_class == 32
    return _Side(rule, records, pointer_bits=32 if narrow else 64)


def _slots(function: Function) -> Iterator[tuple[str, str]]:
    """``(slot, record identity)`` for each value *function* takes or returns
    whose declared type is a record, not a pointer or reference to one."""
    returned = _by_value(
        function.return_type,
        function.return_pointer_depth,
        function.return_type_identities_fact,
        function.return_type_abi_fact,
    )
    explicit = function.return_by_value_fact
    if returned is not None and (explicit is None or explicit.value is not False):
        yield "ret", returned
    for position, param in enumerate(function.params):
        if param.kind is not ParamKind.VALUE:
            continue
        taken = _by_value(
            param.type,
            param.pointer_depth,
            param.type_identities_fact,
            param.type_abi_fact,
        )
        if taken is not None:
            yield f"p{position}", taken


def _by_value(
    spelling: str,
    depth: int,
    identities: _Identities,
    scalar: Fact[AbiFundamental] | None,
) -> str | None:
    if (
        depth
        or any(c in spelling for c in "*&[(")
        or (scalar is not None and scalar.value is not None)
        or identities is None
        or not identities.is_present
        or len(identities.value or ()) != 1
    ):
        return None
    return (identities.value or ("",))[0]


def _trivial(snap: AbiSnapshot, function: Function, slot: str, rec: RecordType) -> bool:
    """Whether the C++ ABI passes *slot* as its value, not as a reference."""
    parsed_as = recorded_lang_mode(snap.ast_toolchain)
    if "c" in (snap.language_profile, parsed_as) or rec.trivial_for_calls is True:
        return True
    advanced = snap.declarations.debug_advanced
    traits = advanced.value_abi_traits if advanced is not None else {}
    stated = dict(
        part.split(":", 1)
        for part in traits.get(function.mangled, "").split("|")
        if ":" in part
    )
    return stated.get(slot) == "trivial"


def _apple_transport(
    before: _Side, after: _Side, was: RecordType, now: RecordType, returned: bool
) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
    """Apple Itanium C++ ABI, non-trivial for calls (1.1, 3.1.1, 3.1.3).

    Require the trivial side to travel directly. A large trivial record
    can already use a pointer. An unknown layout proves no transition.
    """
    if (
        was.size_bits != now.size_bits
        or was.trivial_for_calls is None
        or now.trivial_for_calls is None
        or was.trivial_for_calls == now.trivial_for_calls
    ):
        return None
    direct = (
        before.convention(was, returned)
        if was.trivial_for_calls
        else after.convention(now, returned)
    )
    if direct is None or direct == ("memory",) or (not returned and direct == ("x87",)):
        return None
    indirect = ("sret",) if returned else ("invisible-reference",)
    return (direct, indirect) if was.trivial_for_calls else (indirect, direct)


def _decline_wide_vectors(old: AbiSnapshot, new: AbiSnapshot) -> None:
    """Record each function whose wide vector's place either build leaves open."""
    sides = old.declarations.debug_advanced, new.declarations.debug_advanced
    if sides[0] is None or sides[1] is None:
        return
    before, after = (side.vector_places for side in sides if side is not None)
    for symbol in sorted(before.keys() & after.keys()):
        if "@vector:unknown" in before[symbol] + after[symbol]:
            record_declined(
                symbol,
                "its vector travels in a register or in memory by the instruction "
                "set it was built for, which the debug info does not record",
            )


@registry.detector("value_passing")
def diff_value_passing(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    _decline_wide_vectors(old, new)
    before, after = passing_side(old), passing_side(new)
    if before is None or after is None or before.rule is not after.rule:
        return []
    if before.pointer_bits != after.pointer_bits:
        return []  # another architecture: x32 against x86-64
    changes = []
    decided: dict[
        tuple[str, str, bool], tuple[tuple[str, ...], tuple[str, ...]] | None
    ] = {}
    for symbol, f_old, f_new in iter_matched_function_pairs(
        *reconciled_function_surfaces(old, new), (old, new)
    ):
        new_slots = dict(_slots(f_new))
        moved = []
        for slot, name in _slots(f_old):
            peer = new_slots.get(slot)
            if peer is None:
                continue
            was, now = before.records_by_name.get(name), after.records_by_name.get(peer)
            if was is None or now is None:
                continue
            key = name, peer, slot == "ret"
            if not _trivial(old, f_old, slot, was) or not _trivial(
                new, f_new, slot, now
            ):
                if old.macho is None or new.macho is None or name != peer:
                    continue
                pair = _apple_transport(before, after, was, now, slot == "ret")
                if pair is not None:
                    moved.append((slot, *pair))
                continue
            if slot == "ret" and _reported(before, f_old, f_new):
                continue
            if key not in decided:
                decided[key] = _moved(before, after, *key)
            pair = decided[key]
            if pair is not None and slot != "ret":
                pair = _as_argument(pair[0]), _as_argument(pair[1])
            if pair is not None and pair[0] != pair[1]:
                moved.append((slot, *pair))
        if moved:
            places_before = "|".join(
                f"{slot}:{_words(then)}" for slot, then, _ in moved
            )
            places_after = "|".join(
                f"{slot}:{_words(since)}" for slot, _, since in moved
            )
            changes.append(
                make_change(
                    ChangeKind.VALUE_ABI_TRAIT_CHANGED,
                    symbol=symbol,
                    name=f_old.name,
                    description=(
                        f"By-value aggregate passing changed: {f_old.name} "
                        f"({places_before} → {places_after})"
                    ),
                    old=places_before,
                    new=places_after,
                    entity_id=f_old.entity_id or f_new.entity_id,
                )
            )
    return changes


def _reported(side: _Side, *functions: Function) -> bool:
    """Whether ``record_return_convention`` judges these functions' return:
    it reads LP64 libraries only, not x32."""
    return (side.rule, side.pointer_bits) == ("sysv", 64) and any(
        fn.return_by_value_fact is not None and fn.return_by_value_fact.value is True
        for fn in functions
    )


def _moved(
    before: _Side, after: _Side, old_name: str, new_name: str, returned: bool
) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
    """The two conventions of one record, when its size stayed and they differ.

    A record whose members changed under a convention that stays undecided is
    recorded as not compared.
    """
    old = before.records_by_name.get(old_name)
    new = after.records_by_name.get(new_name)
    if old is None or new is None or old.size_bits != new.size_bits:
        return None
    was, now = before.convention(old, returned), after.convention(new, returned)
    if was is None or now is None:
        size = old.size_bits or 0
        if size <= _MOST_IN_REGISTERS and before.shape(old) != after.shape(new):
            record_declined(
                old_name,
                "its members changed at one size, and whether that moves the value "
                "to other registers is not decided on this target",
            )
        return None
    return (was, now) if differ(was, now) else None


def _as_argument(convention: tuple[str, ...]) -> tuple[str, ...]:
    """x87 returns a ``long double`` on its stack but takes one in memory."""
    return ("memory",) if convention == ("x87",) else convention


def _words(convention: tuple[str, ...]) -> str:
    return convention[0] + (f"({','.join(convention[1:])})" if convention[1:] else "")
