# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""What two versions of one written type say about the type of the slot.

A slot is a parameter, a result, a field, a variable or an alias. This module
answers four questions about its old and new spelling: whether both name the
same type (:attr:`SlotTypes.same`), whether both types are identical at the ABI
by recorded fact (:meth:`SlotTypes.equal`), whether an old binary reads both
types alike (:attr:`SlotTypes.reads_alike`), and which pointers they spell
(:attr:`SlotTypes.pointer_texts`). A C spelling is read by
:mod:`.typedef_type_identity`, a C++ one by :mod:`.cxx_type_identity`.
"""

from __future__ import annotations

from dataclasses import replace
from typing import NamedTuple, cast

from ..model.abi_fundamental import (
    AbiFundamental,
    FundamentalEncoding,
    Indirection,
    abi_equivalent,
)
from ..model.availability import FactStatus
from ..model.call_interface import SYSV_AMD64
from ..model.declarations import Function, Param
from ..model.entities import RecordType, TypeField
from ..model.fact import Fact
from ..model.identity import scope_names
from ..model.snapshot import AbiSnapshot
from ..model.synthetic_key import synthetic_ctor_owner
from .call_axis_shadow import abi_of
from .cxx_scalar_storage import storage_matches
from .cxx_type_identity import (
    C_LINKAGE,
    FILE_SCOPE,
    CxxTypeNames,
    Scope,
    Slot,
    scope_of,
)
from .fact_comparison import FactComparison, compare_facts
from .slot_reading import plain_char_sign, reads_alike
from .typedef_spelling_keys import (
    TypedefSpellingIndex,
    const_levels,
    resolves_to_unqualified_type,
    typedef_spelling_index,
)
from .typedef_type_identity import (
    Computed,
    CType,
    CTypeNames,
    pointer_spellings,
)

#: ``compare_facts``'s ``default``. It is read only for a PARTIAL fact's value,
#: which :meth:`SlotTypes.equal` rejects, so no value is ever taken from it.
UNREAD_DEFAULT: AbiFundamental = cast(AbiFundamental, None)


class Written(NamedTuple):
    """One side's spelling of a slot and the facts recorded with it."""

    spelling: str | None
    abi: Fact[AbiFundamental] | None = None
    #: What the frontend resolved the slot to (``type_identities_fact``).
    identities: Fact[tuple[str, ...]] | None = None

    @property
    def entity(self) -> str | None:
        """The one record or enum, ``""`` for none, ``None`` when not recorded."""
        fact = self.identities
        if fact is None or not fact.is_present or fact.value is None:
            return None
        return fact.value[0] if len(fact.value) == 1 else "" if not fact.value else None

    def slot(self, scope: Scope, *, parameter: bool, cxx: bool) -> Slot:
        """What the name lookup reads; a C name needs only its spelling."""
        if not cxx:
            return Slot(self.spelling, parameter, scope)
        abi = self.abi.value if self.abi is not None and self.abi.is_present else None
        return Slot(self.spelling, parameter, scope, self.entity, abi)


def written_param(param: Param) -> Written:
    return Written(param.type, param.type_abi_fact, param.type_identities_fact)


class SlotPair(NamedTuple):
    """Both sides of one slot and where its names are looked up."""

    old: Written
    new: Written
    scope: Scope
    parameter: bool = False


def _values_equal(
    old: AbiFundamental | None,
    new: AbiFundamental | None,
    *,
    sysv_amd64: bool,
) -> bool:
    """Compare two available scalar facts, excluding pointer and reference slots."""
    if old is None or new is None:
        return False
    if (
        old.indirection is not Indirection.NONE
        or new.indirection is not Indirection.NONE
    ):
        return False
    # Legacy AMD64 snapshots use FLOAT for both padded x87 and IEEE binary128.
    # Size and alignment alone cannot prove either format equivalent.
    if sysv_amd64 and any(
        fact.encoding is FundamentalEncoding.FLOAT
        and fact.size == 16
        and fact.lanes == 0
        for fact in (old, new)
    ):
        return False
    return abi_equivalent(old, new)


#: A side with one of these has, or should have, an ABI fact for the slot.
_STATED = frozenset({FactStatus.PRESENT, FactStatus.PARTIAL, FactStatus.FAILED})


#: One of these names two types under two sets of compiler options
#: (``-mlong-double-64``, ``-funsigned-char``, ``-fshort-wchar``).
_OPTION_TYPES = frozenset({"double long", "char", "wchar_t"})


def _set_by_option(ctype: CType) -> bool:
    return ctype[0] == "leaf" and ctype[2] in _OPTION_TYPES


def _pattern_scope(fn: Function) -> Scope:
    """The scope of a template pattern's member, which has no linker name."""
    entity = fn.entity_id
    if entity is None:
        return C_LINKAGE
    parts = [name.partition("<")[0] for name in scope_names(entity.scope)]
    return Scope("::".join(parts), in_template=True)


class SlotTypes:
    """Per-comparison lookup tables, built on first use, so a pass over n
    changes stays linear: a record's fields by name, and each side's typedefs by
    bare name (a name shared by two typedefs maps to None: not one slot)."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self._fields: dict[int, dict[str, TypeField]] = {}
        self._typedefs: dict[int, dict[str, str | None]] = {}
        self._sysv_amd64: bool | None = None
        self._old = old
        self._new = new
        self._spelling_indexes: dict[int, TypedefSpellingIndex] = {}
        self._names: tuple[CTypeNames, CTypeNames] | None = None
        self._char_signs: tuple[FundamentalEncoding | None, ...] | None = None
        #: Whether both sides were parsed as C.
        self.c_mode = old.language_profile == new.language_profile == "c"
        #: Both sides' function for a symbol.
        self.functions = Computed(self._functions)
        #: The scope both written types of a function or variable are read in.
        self.scopes = Computed(self._scope)
        self._resolved = Computed(self._resolve)
        #: Both sides' result, for a function that both sides have.
        self.returned = Computed(self._returned)
        #: Both sides' parameters, as far as both have one.
        self.parameters = Computed(self._parameters)
        #: The types of both spellings, or ``None`` when one is not proven.
        self.types = Computed(self._slot_types)
        #: Whether both spellings name one type and no recorded fact denies it.
        self.same = Computed(self._same)
        #: Whether an old binary cannot tell the two types apart.
        self.reads_alike = Computed(self._reads_alike)
        #: Whether no slot of a function with an unchanged spelling changed its ABI.
        self.other_slots_agree = Computed(self._other_slots_agree)
        #: The pointers that both spellings name.
        self.pointer_texts = Computed(self._pointer_texts)

    def _functions(self, symbol: str) -> tuple[Function | None, Function | None]:
        return self._old.function_map.get(symbol), self._new.function_map.get(symbol)

    def _scope(self, symbol: str) -> Scope:
        if self.c_mode:
            return FILE_SCOPE
        if not symbol.startswith("_Z") and (owner := synthetic_ctor_owner(symbol)):
            return Scope(owner, in_template="<" in owner)
        old_fn, new_fn = self.functions[symbol]
        if old_fn is not None and new_fn is not None:
            if old_fn.is_extern_c and new_fn.is_extern_c:
                return C_LINKAGE
        elif not symbol.startswith("_Z"):
            return C_LINKAGE
        if not symbol.startswith("_Z") and old_fn is not None:
            return _pattern_scope(old_fn)
        return scope_of(symbol)

    def _resolve(self, key: tuple[Slot, Slot]) -> tuple[CType, CType] | None:
        """Each side's type with its typedef names resolved on that side."""
        if self._names is None:
            kind = CTypeNames if self.c_mode else CxxTypeNames
            self._names = kind.pair(self._old, self._new)
        before, after = (
            names.slots[slot]
            if isinstance(names, CxxTypeNames)
            else names.types[slot.spelling, slot.parameter]
            for names, slot in zip(self._names, key)
        )
        return None if before is None or after is None else (before, after)

    def _returned(self, symbol: str) -> SlotPair | None:
        old, new = self.functions[symbol]
        if old is None or new is None:
            return None
        before, after = (
            Written(
                f.return_type, f.return_type_abi_fact, f.return_type_identities_fact
            )
            for f in (old, new)
        )
        return SlotPair(before, after, self.scopes[symbol])

    def _parameters(self, symbol: str) -> tuple[SlotPair, ...]:
        old, new = self.functions[symbol]
        if old is None or new is None:
            return ()
        scope = self.scopes[symbol]
        return tuple(
            SlotPair(written_param(a), written_param(b), scope, True)
            for a, b in zip(old.params, new.params)
        )

    def _slot_types(self, pair: SlotPair) -> tuple[CType, CType] | None:
        old, new, scope, parameter = pair
        return self._resolved[
            old.slot(scope, parameter=parameter, cxx=not self.c_mode),
            new.slot(scope, parameter=parameter, cxx=not self.c_mode),
        ]

    def _same(self, slot: SlotPair) -> bool:
        """An option such as ``-mlong-double-64`` changes what one name means. A
        fact that only one side states in full leaves that open. In C++ it leaves
        it open only for a type that such an option sets: a frontend that does not
        record the fact for another type says nothing about it."""
        old, new = slot.old, slot.new
        pair = self.types[slot]
        if pair is None or pair[0] != pair[1]:
            return False
        if None not in (old.entity, new.entity) and old.entity != new.entity:
            return False
        agree = self._facts_agree(slot)
        if agree is None:
            if not self.c_mode and not _set_by_option(pair[0]):
                return True
            return self._no_fact_stated(slot)
        return agree

    def _reads_alike(self, slot: SlotPair) -> bool:
        pair = self.types[slot]
        if pair is None or not self.sysv_amd64:
            return False
        if self._char_signs is None:
            self._char_signs = plain_char_sign(self._old), plain_char_sign(self._new)
        if not reads_alike(*pair, *self._char_signs):
            return False
        agree = self._facts_agree(slot)
        return self._no_fact_stated(slot) if agree is None else agree

    def storage_alike(self, slot: SlotPair | None) -> bool:
        if slot is None or not self.sysv_amd64:
            return False
        pair = self.types[slot]
        if pair is None or not storage_matches(self._old, self._new, *pair):
            return False
        agree = self._facts_agree(slot)
        return self._no_fact_stated(slot) if agree is None else agree

    def _other_slots_agree(self, symbol: str) -> bool:
        """``-mlong-double-64`` changes such a slot and breaks the call there."""
        slots = (self.returned[symbol], *self.parameters[symbol])
        return not any(
            slot is not None
            and slot.old.spelling == slot.new.spelling
            and slot.old.abi != slot.new.abi
            and self._may_differ(slot)
            for slot in slots
        )

    def _may_differ(self, slot: SlotPair) -> bool:
        """Whether the facts deny one ABI, or leave open what an option set."""
        agree = self._facts_agree(slot)
        if agree is not None:
            return not agree
        pair = self.types[slot]
        return (
            pair is not None
            and _set_by_option(pair[0])
            and not self._no_fact_stated(slot)
        )

    @staticmethod
    def _no_fact_stated(slot: SlotPair) -> bool:
        return not any(
            f is not None and f.status in _STATED for f in (slot.old.abi, slot.new.abi)
        )

    def _facts_agree(self, slot: SlotPair) -> bool | None:
        """Whether no recorded fact denies one ABI; ``None`` when the two facts
        cannot be compared."""
        old, new = slot.old, slot.new
        facts = compare_facts(old.abi, new.abi, UNREAD_DEFAULT)
        if not facts.is_comparable or facts.degraded:
            return None
        before = self._decimal_value(self._old, facts.old_value, old.spelling)
        after = self._decimal_value(self._new, facts.new_value, new.spelling)
        return before is None or after is None or abi_equivalent(before, after)

    def _pointer_texts(self, slot: SlotPair) -> tuple[str, str] | None:
        pair = self.types[slot]
        return pointer_spellings(*pair) if pair else None

    @property
    def sysv_amd64(self) -> bool:
        if self._sysv_amd64 is None:
            self._sysv_amd64 = abi_of(self._old) == abi_of(self._new) == SYSV_AMD64
        return self._sysv_amd64

    def _decimal_value(
        self, snap: AbiSnapshot, value: AbiFundamental | None, spelling: str | None
    ) -> AbiFundamental | None:
        # Earlier native GCC snapshots used the same REAL_TYPE encoding for
        # decimal and binary formats. Repair only an explicitly resolved
        # decimal spelling with the expected storage width.
        if (
            not self.sysv_amd64
            or snap.ast_producer != "gcc-experimental"
            or snap.language_profile != "c"
            or not spelling
            or value is None
            or value.encoding is not FundamentalEncoding.FLOAT
            or value.indirection is not Indirection.NONE
            or value.lanes
            or value.size not in {4, 8, 16}
        ):
            return value
        if not resolves_to_unqualified_type(
            spelling, f"_Decimal{value.size * 8}", snap, self._aliases(snap)
        ):
            return value
        return replace(value, encoding=FundamentalEncoding.DECIMAL_FLOAT)

    def _aliases(self, snap: AbiSnapshot) -> TypedefSpellingIndex:
        aliases = self._spelling_indexes.get(id(snap))
        if aliases is None:
            aliases = typedef_spelling_index(snap)
            self._spelling_indexes[id(snap)] = aliases
        return aliases

    def equal_objects(
        self, facts: FactComparison[AbiFundamental], old: str | None, new: str | None
    ) -> bool:
        """:meth:`equal` for the type of an object that a client can write to.

        A ``const`` object is in read-only storage, so gaining or losing the
        qualifier is a change that size and encoding do not show. A name that
        does not resolve proves nothing about it."""
        if not self.equal(facts, old, new):
            return False
        before, after = (
            const_levels(spelling or "", snap, self._aliases(snap))
            for spelling, snap in (
                (old, self._old),
                (new, self._new),
            )
        )
        return before is not None and before == after

    def equal(
        self, facts: FactComparison[AbiFundamental], old: str | None, new: str | None
    ) -> bool:
        """Whether both types are fundamental with equal recorded ABI *facts*."""
        if not facts.is_comparable or facts.degraded:
            return False
        return _values_equal(
            self._decimal_value(self._old, facts.old_value, old),
            self._decimal_value(self._new, facts.new_value, new),
            sysv_amd64=self.sysv_amd64,
        )

    def field(self, record: RecordType, field_name: str) -> TypeField | None:
        by_name = self._fields.get(id(record))
        if by_name is None:
            by_name = {}
            for fld in record.fields:
                by_name.setdefault(fld.name, fld)
            self._fields[id(record)] = by_name
        return by_name.get(field_name)

    def typedef_name(self, snap: AbiSnapshot, bare: str) -> str | None:
        by_bare = self._typedefs.get(id(snap))
        if by_bare is None:
            seen: dict[str, set[str]] = {}
            decls = snap.declarations
            for q in (*decls.typedefs_qualified, *decls.typedefs):
                seen.setdefault(q.rsplit("::", 1)[-1], set()).add(q)
            by_bare = {
                b: (next(iter(names)) if len(names) == 1 else None)
                for b, names in seen.items()
            }
            self._typedefs[id(snap)] = by_bare
        return by_bare.get(bare)
