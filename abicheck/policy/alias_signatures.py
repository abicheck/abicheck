# SPDX-License-Identifier: Apache-2.0
"""Signature changes of an export whose code debug info names differently.

``int put_p(void *) __attribute__((alias("put_u")))`` leaves one entry in the
debug info: ``put_u`` with the types of its own definition. The type the header
gives ``put_p`` is not stated. When one side binds the export that way, a
difference in type may be a difference between ``put_u`` and ``put_p``, which
no caller sees. The registers settle what matters to an old program: a caller
of the export runs that code. Equal registers make the finding a risk; others
leave it as it is.
"""

from __future__ import annotations

from typing import Any

from ..model import AbiSnapshot
from ..model.abi_fundamental import Indirection, RegisterClass, register_class
from ..model.availability import FactStatus
from ..model.call_interface import returns_scalar_register
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.declarations import Function
from ..model.resolved_type import (
    C_DEFINITION_SLOT,
    FIELD_SLOT,
    OTHER_DEFINITION_SLOT,
    RETURN_SLOT,
    parameter_slot,
    slot_key,
)

__all__ = ["qualify_alias_signatures"]

ALIAS_RULE = "signature-of-other-definition"
ALIAS_REASON = (
    "debug info describes the code of this export under another function's name "
    "and does not state the type the export is declared with; both sides use "
    "the same registers"
)
_SIGNATURE_KINDS = frozenset(
    {
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.FUNC_RETURN_CHANGED,
        ChangeKind.PARAM_POINTER_LEVEL_CHANGED,
        ChangeKind.RETURN_POINTER_LEVEL_CHANGED,
        ChangeKind.PARAM_POINTEE_QUALIFIER_ADDED,
        ChangeKind.PARAM_POINTEE_QUALIFIER_CHANGED,
        ChangeKind.PARAM_RESTRICT_ADDED,
        ChangeKind.PARAM_RESTRICT_CHANGED,
        ChangeKind.FUNC_RETURN_POINTEE_QUALIFIER_ADDED,
        ChangeKind.FUNC_RETURN_POINTEE_QUALIFIER_CHANGED,
        ChangeKind.FUNC_RETURN_POINTEE_QUALIFIER_REMOVED,
    }
)
_VOID = ("void",)
_MAX_DEPTH = 8

#: How a value travels, comparable between two snapshots; ``None``: unknown.
_Image = tuple[Any, ...]


class _Side:
    def __init__(self, snap: AbiSnapshot) -> None:
        self.snap = snap
        self.slots = snap.resolved_slot_types or {}
        self.word = 8 if snap.elf is not None and snap.elf.elf_class == 64 else 4

    def definition(self, symbol: str) -> str:
        """The name debug info has the code of *symbol* under."""
        return self.slots.get(slot_key(OTHER_DEFINITION_SLOT, symbol), symbol)

    def convention(self, symbol: str) -> str:
        debug = self.snap.declarations.debug_advanced
        stated = {} if debug is None else debug.calling_conventions
        return stated.get(self.definition(symbol), "normal")

    def _triviality(self, symbol: str, slot: str) -> str | None:
        """How debug info says the record in *slot* (``ret``, ``p0``) passes."""
        if slot_key(C_DEFINITION_SLOT, symbol) in self.slots:
            return "trivial"
        debug = self.snap.declarations.debug_advanced
        traits = {} if debug is None else debug.value_abi_traits
        for part in traits.get(self.definition(symbol), "").split("|"):
            name, _, trait = part.partition(":")
            if name == slot:
                return trait
        return None

    def image(self, key: str, fact: Any, depth: int = 0) -> _Image | None:
        """How a value of the type in the slot *key* is represented."""
        text = self.slots.get(key)
        if text is None or depth > _MAX_DEPTH:
            return None
        if text == "void":
            return _VOID
        if text.endswith(("*", "&", "* const", "* volatile", "* const volatile")):
            if "::*" in text.rpartition("}")[2]:
                return ("member pointer", text)
            return ("word", self.word)
        if fact is not None and fact.status is FactStatus.PRESENT and fact.value:
            value = fact.value
            if value.indirection is not Indirection.NONE:
                return ("word", self.word)
            group = register_class(value)
            if group is RegisterClass.INTEGER and value.size >= 4:
                # A sub-word value is also extended, by its sign.
                return ("word", value.size)
            return (group.value, value.encoding, value.size, value.lanes)
        return self._layout(text, depth)

    def _layout(self, text: str, depth: int) -> _Image | None:
        name = text.removesuffix(" const")
        record = self.snap.type_by_name(name)
        if (
            record is None
            or record.is_opaque
            or not record.size_bits
            or record.resolved_bases()
            or record.resolved_virtual_bases()
        ):
            return None
        members: list[Any] = [record.is_union, record.size_bits, record.alignment_bits]
        owner = record.qualified_name or record.name
        for field in record.fields:
            key = slot_key(FIELD_SLOT, owner, field.name)
            held = self.image(key, field.type_abi_fact, depth + 1)
            if held is None:
                held = ("type", self.slots.get(key) or None)
                if held[1] is None:
                    return None
            members.append((field.offset_bits, field.bitfield_bits, held))
        return ("record", *members)

    def result(self, function: Function) -> _Image | None:
        symbol = function.mangled
        found = self.image(slot_key(RETURN_SLOT, symbol), function.return_type_abi_fact)
        return self._passed(found, symbol, "ret")

    def parameters(self, function: Function) -> list[_Image | None]:
        symbol = function.mangled
        return [
            self._passed(
                self.image(slot_key(parameter_slot(i), symbol), p.type_abi_fact),
                symbol,
                f"p{i}",
            )
            for i, p in enumerate(function.params)
        ]

    def _passed(self, image: _Image | None, symbol: str, slot: str) -> _Image | None:
        if image is None or image[0] != "record":
            return image
        trait = self._triviality(symbol, slot)
        return (*image, trait) if trait in ("trivial", "nontrivial") else None


def _same_registers(symbol: str, old: _Side, new: _Side) -> bool:
    before = old.snap.function_map.get(symbol)
    after = new.snap.function_map.get(symbol)
    if (
        before is None
        or after is None
        or before.is_variadic != after.is_variadic
        or old.convention(symbol) != new.convention(symbol)
    ):
        return False
    given, taken = old.parameters(before), new.parameters(after)
    if None in given or given != taken:
        return False
    was, now = old.result(before), new.result(after)
    if was == _VOID and now != _VOID:
        # The old caller reads no result. One in memory needs an address and
        # one on the x87 stack has to be popped.
        return now == ("word", new.word) or returns_scalar_register(
            after.return_type_abi_fact, after.return_type
        )
    return was is not None and was == now


def qualify_alias_signatures(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> None:
    """Grade the signature changes that may only be those of another name."""
    if old.from_headers or new.from_headers:
        return  # the headers declare the export's own type
    prefix = slot_key(OTHER_DEFINITION_SLOT, "")
    bound = {
        key[len(prefix) :]
        for side in (old, new)
        for key in side.resolved_slot_types or {}
        if key.startswith(prefix)
    }
    if not bound:
        return
    sides = _Side(old), _Side(new)
    risky = Verdict.COMPATIBLE_WITH_RISK
    for change in changes:
        if (
            change.kind in _SIGNATURE_KINDS
            and change.symbol in bound
            and change.effective_verdict not in (risky, Verdict.COMPATIBLE)
            and _same_registers(change.symbol, *sides)
        ):
            change.effective_verdict = risky
            change.modulation_rule = ALIAS_RULE
            change.modulation_reason = ALIAS_REASON
