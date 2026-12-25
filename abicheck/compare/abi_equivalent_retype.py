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

"""Retypes between ABI-identical fundamental types (schema v69).

``FUNC_PARAMS_CHANGED``, ``FUNC_RETURN_CHANGED``, ``TYPE_FIELD_TYPE_CHANGED``
and ``VAR_TYPE_CHANGED`` compare the *spelled* type of a slot. A change of
spelling between two types the compiler passes, stores and returns identically
(``long`` -> ``long long`` on LP64, ``char`` -> ``signed char``,
``enum E`` -> ``unsigned int``) is not
an ABI change, so it must not read as a break.

This pass runs once per comparison, after the detectors. It re-reads, for each
such change, the two declarations that *same-symbol* pairing matched and
compares only the slots whose spelling differs. A change is re-classified as
``ABI_EQUIVALENT_TYPE_CHANGED`` (compatible with risk: callers still see a
different declared type, which matters for overloads, templates and function
pointer types) only when **every** differing slot carries an ABI fact on both
sides and the facts are equal (:func:`abicheck.model.abi_fundamental.
abi_equivalent`), and nothing else about the slot differs (the pointer kind).

A field whose type is a pointer or reference (any depth: ``T *``,
``T **``, ``T &``, ``const T *``) to a record that was *renamed* is the same
kind of change: the slot stores an address either way, and the field's offset
is unchanged. It is re-classified the same way only when the old pointee name
is gone from the new side, the new pointee name is absent from the old side
(a rename, not a repointing at another existing type), the pointer shape is
spelled identically, and the two pointee records have the same size,
alignment and member offsets (or are both opaque). The rename itself stays
visible as its own finding (``TYPE_REMOVED``/``TAG_TYPE_RENAMED``), which
carries the source break.

A slot respelled through a typedef to the *same* C type (``void *`` ->
``handle_t``) is re-classified the same way, whatever the type is
(:mod:`abicheck.compare.typedef_type_identity`). When such a respelling also
changes only the qualifiers behind the pointer (``void *`` -> ``cbuf_t`` under
``typedef const void *cbuf_t;``), the change becomes the qualifier finding the
direct spelling gives. A ``RETURN_POINTER_LEVEL_CHANGED`` that only counted
the stars of an unresolved alias is dropped when both resolved types have the
same depth. All of this needs file-scope declarations: C, or in a C++ parse
functions with C linkage and global functions that are not template instances.
Elsewhere a name's meaning depends on a scope that the spelling does not state,
and only a type spelled from keywords alone (``long *``) is resolved.
A complete type behind a pointer or array keeps its break when it is respelled
through a typedef, because no frontend records the attributes of a typedef.

Any other change whose slots an old binary reads alike
(:mod:`abicheck.compare.slot_reading`: ``long *`` -> ``long long *``) keeps its
kind and gets ``Change.binary_preserved``: a source break, not an ABI break.

It never raises a verdict. A C++ retype to or from an enumeration keeps the
ABI and still breaks clients' source, so that finding stays an API break
(:mod:`abicheck.compare.enum_conversion`). A slot without a fact on either side (a pointer, a
struct, a pre-v69 document, a producer that did not record one) keeps its
break, as before. A replacement whose old and new symbol differ is not
reclassified here: the old symbol is gone, which is a break whatever the
types.
"""

from __future__ import annotations

import operator
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from enum import IntEnum
from functools import partial
from typing import NamedTuple, cast

from ..model.abi_fundamental import (
    AbiFundamental,
    FundamentalEncoding,
    Indirection,
    abi_equivalent,
)
from ..model.availability import FactStatus
from ..model.call_interface import SYSV_AMD64
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function, Param, Variable
from ..model.entities import RecordType, TypeField
from ..model.fact import Fact, replace_with_fact_sync
from ..model.snapshot import AbiSnapshot
from .c_fixed_array_spelling import equivalent_c_complex_arrays
from .call_axis_shadow import abi_of
from .enum_conversion import enum_conversion_verdict
from .fact_comparison import FactComparison, compare_facts
from .parameter_facts import (
    ParameterView,
    pointee_qualifier_changes,
    return_pointee_qualifier_changes,
)
from .renamed_pointee import pointee_renamed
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
    names_no_scope,
    pointer_depth,
    pointer_spellings,
)

__all__ = ["refine_abi_equivalent_retypes"]

_RETYPE_KINDS = frozenset(
    {
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
        ChangeKind.FUNC_RETURN_CHANGED,
        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
        # The DWARF layout tier's spelling of a field retype (type_layout_diff):
        # its change names the record and the field the same way.
        ChangeKind.STRUCT_FIELD_TYPE_CHANGED,
        ChangeKind.VAR_TYPE_CHANGED,
        ChangeKind.TYPEDEF_BASE_CHANGED,
    }
)

#: Every kind this pass can re-kind, replace or drop.
_REFINED_KINDS = _RETYPE_KINDS | {ChangeKind.RETURN_POINTER_LEVEL_CHANGED}

_SIGNATURE_KINDS = frozenset(
    {ChangeKind.FUNC_PARAMS_CHANGED, ChangeKind.FUNC_RETURN_CHANGED}
)


#: ``compare_facts``'s ``default``. It is read only for a PARTIAL fact's value,
#: which :meth:`_Index.equal` rejects, so no value is ever taken from it.
_UNREAD_DEFAULT: AbiFundamental = cast(AbiFundamental, None)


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


def _params_relation(
    old_params: Sequence[Param],
    new_params: Sequence[Param],
    index: _Index,
    *,
    file_scope: bool,
) -> _Relation:
    """The weakest relation among the slots whose spelling differs.

    Requires equal length, and that at least one slot's spelling differs (a
    change with no differing spelling is not a retype and is left alone).
    """
    if len(old_params) != len(new_params) or not old_params:
        return _Relation.UNPROVEN
    found: list[_Relation] = []
    for old_p, new_p in zip(old_params, new_params):
        same_kind = old_p.kind == new_p.kind
        if old_p.type == new_p.type:
            if not same_kind:
                return _Relation.UNPROVEN
            continue
        found.append(
            index.relation[
                _Retype(
                    (old_p.type, new_p.type, True),
                    compare_facts(
                        old_p.type_abi_fact, new_p.type_abi_fact, _UNREAD_DEFAULT
                    ),
                    (old_p.type_abi_fact, new_p.type_abi_fact),
                    file_scope=file_scope,
                    by_fact=same_kind,
                )
            ]
        )
        if found[-1] is _Relation.UNPROVEN:
            break
    return min(found, default=_Relation.UNPROVEN)


def _slots(fn: Function) -> list[tuple[str, _SlotFact]]:
    params = ((p.type, p.type_abi_fact) for p in fn.params)
    return [(fn.return_type, fn.return_type_abi_fact), *params]


def _function_relation(change: Change, index: _Index) -> _Relation:
    old_fn, new_fn = index.functions[change.symbol]
    if old_fn is None or new_fn is None:
        return _Relation.UNPROVEN
    if not index.other_slots_agree[change.symbol]:
        return _Relation.UNPROVEN
    file_scope = index.c_functions[change.symbol]
    if change.kind is not ChangeKind.FUNC_RETURN_CHANGED:
        return _params_relation(
            old_fn.params, new_fn.params, index, file_scope=file_scope
        )
    if old_fn.return_type == new_fn.return_type:
        return _Relation.UNPROVEN
    return index.relation[
        _Retype(
            (old_fn.return_type, new_fn.return_type, False),
            compare_facts(
                old_fn.return_type_abi_fact,
                new_fn.return_type_abi_fact,
                _UNREAD_DEFAULT,
            ),
            (old_fn.return_type_abi_fact, new_fn.return_type_abi_fact),
            file_scope=file_scope,
        )
    ]


def _global_function(mangled: str) -> bool:
    """Whether an Itanium name is ``::name`` and not a template instance."""
    match = re.match(r"_Z(\d+)", mangled)
    if match is None:
        return False
    after_name = mangled[match.end() + int(match[1]) :]
    return bool(after_name) and not after_name.startswith("I")


def _qualifier_only_respelling(change: Change, index: _Index) -> list[Change] | None:
    """The qualifier findings that replace a signature change made only of
    typedef respellings and qualifiers behind a pointer; ``None`` otherwise.

    An empty list means that the parameter detector reports all of them."""
    old_fn, new_fn = index.functions[change.symbol]
    if old_fn is None or new_fn is None or not index.c_functions[change.symbol]:
        return None
    name = change.demangled_symbol or old_fn.name
    if change.kind is ChangeKind.FUNC_RETURN_CHANGED:
        texts = index.pointer_texts[old_fn.return_type, new_fn.return_type, False]
        if texts is None:
            return None
        return (
            return_pointee_qualifier_changes(
                change.symbol,
                name,
                *texts,
                entity_id=change.entity_id,
                c_callable=True,
            )
            or None
        )
    if len(old_fn.params) != len(new_fn.params):
        return None
    found: list[Change] = []
    requalified = False
    for old_p, new_p in zip(old_fn.params, new_fn.params):
        if old_p.type == new_p.type:
            continue
        slot = (old_p.type, new_p.type, True)
        facts = old_p.type_abi_fact, new_p.type_abi_fact
        compared = compare_facts(*facts, _UNREAD_DEFAULT)
        if index.same_type[slot, compared, facts]:
            continue
        texts = index.pointer_texts[slot]
        if texts is None:
            return None
        written, resolved = (
            _slot_qualifier_changes(change, name, old_p.name, *types)
            for types in ((old_p.type, new_p.type), texts)
        )
        if not resolved:
            return None
        requalified = True
        # The parameter detector already reports a directly spelled slot.
        found.extend(() if written else resolved)
    return found if requalified else None


def _slot_qualifier_changes(
    change: Change, name: str, label: str, before: str, after: str
) -> list[Change]:
    old_view, new_view = ParameterView(None), ParameterView(None)
    old_view.names, old_view.types, new_view.types = (label,), (before,), (after,)
    return pointee_qualifier_changes(
        change.symbol, name, old_view, new_view, entity_id=change.entity_id
    )


def _false_return_depth(change: Change, index: _Index) -> bool:
    """A return depth counted on an unresolved alias (clang) is no change.

    An unresolved alias can only hide levels. A recorded depth above that of
    the resolved spelling has another cause, and the finding stays.
    """
    old_fn, new_fn = index.functions[change.symbol]
    if old_fn is None or new_fn is None or not index.c_functions[change.symbol]:
        return False
    pair = index.c_types[old_fn.return_type, new_fn.return_type, False]
    if pair is None:
        return False
    depth = pointer_depth(pair[0])
    return depth == pointer_depth(pair[1]) and depth >= max(
        old_fn.return_pointer_depth, new_fn.return_pointer_depth
    )


def _field_relation(
    change: Change, old: AbiSnapshot, new: AbiSnapshot, index: _Index
) -> _Relation:
    # TYPE_FIELD_TYPE_CHANGED names the record in ``symbol``; the DWARF layout tier's
    # STRUCT_FIELD_TYPE_CHANGED names ``record::field`` there.
    name = change.qualified_name or change.symbol
    if change.kind is ChangeKind.STRUCT_FIELD_TYPE_CHANGED and "::" in name:
        name = name.rsplit("::", 1)[0]
    old_rec: RecordType | None = old.type_by_name(name)
    new_rec: RecordType | None = new.type_by_name(name)
    if old_rec is None or new_rec is None or not change.field_name:
        return _Relation.UNPROVEN
    old_f = index.field(old_rec, change.field_name)
    new_f = index.field(new_rec, change.field_name)
    if old_f is None or new_f is None or old_f.type == new_f.type:
        return _Relation.UNPROVEN
    if pointee_renamed(old_f, new_f, old, new):
        return _Relation.SAME
    # C++ is read only at file scope and outside a template. A typedef member of
    # such a record makes the lookup ambiguous, so its names prove nothing.
    file_scope = index.c_mode or all(
        (r.qualified_name or r.name).isidentifier() for r in (old_rec, new_rec)
    )
    return index.relation[
        _Retype(
            (old_f.type, new_f.type, False),
            compare_facts(old_f.type_abi_fact, new_f.type_abi_fact, _UNREAD_DEFAULT),
            (old_f.type_abi_fact, new_f.type_abi_fact),
            file_scope=file_scope,
        )
    ]


_Slot = tuple[str, str, bool]
_SlotFact = Fact[AbiFundamental] | None
_SlotFacts = tuple[_SlotFact, _SlotFact]
#: Whether a slot holds a relation, given the ABI fact of each side.
_Proof = Mapping[tuple[_Slot, FactComparison[AbiFundamental], _SlotFacts], bool]


class _Relation(IntEnum):
    """What is proven about the two types of a slot, weakest first."""

    UNPROVEN = 0
    #: Two types in source, one reading for an old binary.
    READS_ALIKE = 1
    #: One type, or two names of one value.
    SAME = 2


#: A side with one of these has, or should have, an ABI fact for the slot.
_STATED = frozenset({FactStatus.PRESENT, FactStatus.PARTIAL, FactStatus.FAILED})


class _Retype(NamedTuple):
    """One slot whose spelling changed, as a declaration carries it."""

    slot: _Slot
    facts: FactComparison[AbiFundamental]
    #: The two facts themselves, for a pair that cannot be compared.
    each: _SlotFacts
    #: Otherwise only a spelling from keywords alone is resolved.
    file_scope: bool
    #: Whether two scalars with equal ABI facts are the same.
    by_fact: bool = True
    #: The slot is an object that clients can write to.
    written_by_clients: bool = False


class _Index:
    """Per-call lookup tables, built on first use, so a pass over n changes
    stays linear: a record's fields by name, and each side's typedefs by bare
    name (a name shared by two typedefs maps to None: not one slot)."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self._fields: dict[int, dict[str, TypeField]] = {}
        self._typedefs: dict[int, dict[str, str | None]] = {}
        self._old = old
        self._new = new
        self._spelling_indexes: dict[int, TypedefSpellingIndex] = {}
        self._c_names: tuple[CTypeNames, CTypeNames] | None = None
        self._char_signs: tuple[FundamentalEncoding | None, ...] | None = None
        #: Whether both sides were parsed as C.
        self.c_mode = old.language_profile == new.language_profile == "c"
        self.sysv_amd64 = abi_of(old) == abi_of(new) == SYSV_AMD64
        #: Both sides' function for a symbol.
        self.functions = Computed(self._functions)
        #: Whether both written types of a symbol are looked up at file scope.
        self.c_functions = Computed(self._is_c_function)
        #: Whether no slot of a symbol with an unchanged spelling changed its ABI.
        self.other_slots_agree = Computed(self._other_slots_agree)
        #: Tables keyed by ``(old spelling, new spelling, is a parameter)``.
        self.c_types = Computed(self._c_types)
        #: Whether a spelling means the same in every scope.
        self.keywords = Computed(names_no_scope)
        self.relation = Computed(self._relate)
        #: Keyed by the slot and the ABI fact of each side.
        self.same_type: _Proof = Computed(partial(self._proven, operator.eq))
        #: The same keys, for types that an old binary cannot tell apart.
        self.reads_alike: _Proof = Computed(partial(self._proven, self._alike))
        self.pointer_texts = Computed(self._pointer_texts)

    def _functions(self, symbol: str) -> tuple[Function | None, Function | None]:
        return self._old.function_map.get(symbol), self._new.function_map.get(symbol)

    def _is_c_function(self, symbol: str) -> bool:
        if self.c_mode:
            return True
        old_fn, new_fn = self.functions[symbol]
        if old_fn is None or new_fn is None:
            return False
        names = {f.mangled for f in (old_fn, new_fn) if not f.is_extern_c}
        return all(_global_function(name) for name in names)

    def _other_slots_agree(self, symbol: str) -> bool:
        """``-mlong-double-64`` changes such a slot and breaks the call there."""
        slots = [_slots(fn) for fn in self.functions[symbol] if fn is not None]
        for (before, old_fact), (after, new_fact) in zip(slots[0], slots[-1]):
            if before == after and old_fact != new_fact:
                facts = compare_facts(old_fact, new_fact, _UNREAD_DEFAULT)
                if facts.is_comparable and not self.equal(facts, before, after):
                    return False
        return True

    def file_scope_typedef(self, name: str) -> bool:
        return all(self.typedef_name(s, name) == name for s in (self._old, self._new))

    def _c_types(self, slot: _Slot) -> tuple[CType, CType] | None:
        """Each side's type with its typedef names resolved on that side."""
        if self._c_names is None:
            self._c_names = CTypeNames.pair(self._old, self._new)
        before = self._c_names[0].types[slot[0], slot[2]]
        after = self._c_names[1].types[slot[1], slot[2]]
        return None if before is None or after is None else (before, after)

    def _alike(self, before: CType, after: CType) -> bool:
        if not self.sysv_amd64:
            return False
        if self._char_signs is None:
            self._char_signs = plain_char_sign(self._old), plain_char_sign(self._new)
        return reads_alike(before, after, *self._char_signs)

    def _proven(
        self,
        holds: Callable[[CType, CType], bool],
        key: tuple[_Slot, FactComparison[AbiFundamental], _SlotFacts],
    ) -> bool:
        """Whether *holds* is true of both types and no recorded fact denies it.

        An option such as ``-mlong-double-64`` changes what one name means. A
        fact that only one side states in full leaves that open."""
        slot, facts, each = key
        pair = self.c_types[slot]
        if pair is None or not holds(*pair):
            return False
        if not facts.is_comparable or facts.degraded:
            return not any(f is not None and f.status in _STATED for f in each)
        old = self._decimal_value(self._old, facts.old_value, slot[0])
        new = self._decimal_value(self._new, facts.new_value, slot[1])
        return old is None or new is None or abi_equivalent(old, new)

    def _pointer_texts(self, slot: _Slot) -> tuple[str, str] | None:
        pair = self.c_types[slot]
        return pointer_spellings(*pair) if pair else None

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

    def _relate(self, asked: _Retype) -> _Relation:
        """The one answer for a slot, whatever declaration carries it."""
        slot = asked.slot
        key = (slot, asked.facts, asked.each)
        named = asked.file_scope or all(self.keywords[name] for name in slot[:2])
        if named and self.same_type[key]:
            return _Relation.SAME
        if asked.by_fact:
            equal = self.equal_objects if asked.written_by_clients else self.equal
            if equal(asked.facts, slot[0], slot[1]):
                return _Relation.SAME
        if named and self.reads_alike[key]:
            return _Relation.READS_ALIKE
        return _Relation.UNPROVEN

    def equal_objects(
        self,
        comparison: FactComparison[AbiFundamental],
        old_spelling: str | None,
        new_spelling: str | None,
    ) -> bool:
        """:meth:`equal` for the type of an object that a client can write to.

        A ``const`` object is in read-only storage, so gaining or losing the
        qualifier is a change that size and encoding do not show. A name that
        does not resolve proves nothing about it."""
        if not self.equal(comparison, old_spelling, new_spelling):
            return False
        before, after = (
            const_levels(spelling or "", snap, self._aliases(snap))
            for spelling, snap in (
                (old_spelling, self._old),
                (new_spelling, self._new),
            )
        )
        return before is not None and before == after

    def equal(
        self,
        comparison: FactComparison[AbiFundamental],
        old_spelling: str | None,
        new_spelling: str | None,
    ) -> bool:
        if not comparison.is_comparable or comparison.degraded:
            return False
        return _values_equal(
            self._decimal_value(self._old, comparison.old_value, old_spelling),
            self._decimal_value(self._new, comparison.new_value, new_spelling),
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


def _variable_relation(
    change: Change, old: AbiSnapshot, new: AbiSnapshot, index: _Index
) -> _Relation:
    old_var: Variable | None = old.var_by_mangled(change.symbol)
    new_var: Variable | None = new.var_by_mangled(change.symbol)
    if old_var is None or new_var is None or old_var.type == new_var.type:
        return _Relation.UNPROVEN
    return index.relation[
        _Retype(
            (old_var.type, new_var.type, False),
            compare_facts(
                old_var.type_abi_fact, new_var.type_abi_fact, _UNREAD_DEFAULT
            ),
            (old_var.type_abi_fact, new_var.type_abi_fact),
            file_scope=index.c_mode or not change.symbol.startswith("_Z"),
            written_by_clients=True,
        )
    ]


def _typedef_fact(
    snap: AbiSnapshot, bare: str, index: _Index
) -> Fact[AbiFundamental] | None:
    """The target fact of the one typedef named *bare* (any scope), or None.

    A bare name shared by two typedefs is not one slot, so it reads no fact.
    """
    name = index.typedef_name(snap, bare)
    if name is None:
        return None
    return (snap.typedef_abi_facts or {}).get(name)


def _typedef_relation(
    change: Change, old: AbiSnapshot, new: AbiSnapshot, index: _Index
) -> _Relation:
    if change.old_value == change.new_value:
        return _Relation.UNPROVEN
    before = _typedef_fact(old, change.symbol, index)
    after = _typedef_fact(new, change.symbol, index)
    return index.relation[
        _Retype(
            (change.old_value or "", change.new_value or "", False),
            compare_facts(before, after, _UNREAD_DEFAULT),
            (before, after),
            file_scope=index.c_mode or index.file_scope_typedef(change.symbol),
            written_by_clients=True,
        )
    ]


def _c_record_field_target(
    snap: AbiSnapshot, change: Change, index: _Index
) -> tuple[tuple[str, ...], str, bool] | None:
    owner = snap.type_by_name(change.qualified_name or change.symbol)
    if owner is None or not change.field_name:
        return None
    field = index.field(owner, change.field_name)
    if field is None:
        return None
    identity = field.type_identities_fact
    if identity is None or not identity.is_present or not identity.value:
        return None
    spelling = field.type.strip()
    followed: set[str] = set()
    while spelling.isidentifier():
        target = snap.declarations.typedefs.get(spelling)
        if target is None:
            break
        if spelling in followed:
            return None
        followed.add(spelling)
        spelling = target.strip()
    record = spelling.removeprefix("struct ").removeprefix("union ")
    if not record.isidentifier() or snap.type_by_name(record) is None:
        return None
    return identity.value, record, bool(followed)


def _c_field_typedef_respelling(
    change: Change, old: AbiSnapshot, new: AbiSnapshot, index: _Index
) -> bool:
    if (
        change.kind is not ChangeKind.TYPE_FIELD_TYPE_CHANGED
        or old.language_profile != "c"
        or new.language_profile != "c"
        or change.old_value == change.new_value
    ):
        return False
    if index.sysv_amd64 and change.old_value and change.new_value:
        if equivalent_c_complex_arrays(change.old_value, change.new_value, old, new):
            return True
    before = _c_record_field_target(old, change, index)
    after = _c_record_field_target(new, change, index)
    return (
        before is not None
        and after is not None
        and before[:2] == after[:2]
        and (before[2] or after[2])
    )


def _relation(
    change: Change, old: AbiSnapshot, new: AbiSnapshot, index: _Index
) -> _Relation:
    if change.kind not in _RETYPE_KINDS:
        return _Relation.UNPROVEN
    if change.kind is ChangeKind.TYPEDEF_BASE_CHANGED:
        return _typedef_relation(change, old, new, index)
    if change.kind in (
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
        ChangeKind.FUNC_RETURN_CHANGED,
    ):
        return _function_relation(change, index)
    if change.kind in (
        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
        ChangeKind.STRUCT_FIELD_TYPE_CHANGED,
    ):
        return _field_relation(change, old, new, index)
    return _variable_relation(change, old, new, index)


def refine_abi_equivalent_retypes(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes* with each provably ABI-equal retype re-kinded.

    A C field respelling through a typedef to the same record is filtered.
    Every other change, and every change this pass cannot prove, passes through
    unchanged and in order. The re-kinded change keeps its names and old/new
    spellings; a field's is stated on its record, once, whichever evidence
    layer reported it.
    """
    if not any(change.kind in _REFINED_KINDS for change in changes):
        return changes
    result: list[Change] = []
    stated: set[tuple[object, ...]] = set()
    index = _Index(old, new)
    for change in changes:
        if _c_field_typedef_respelling(change, old, new, index):
            continue
        if (
            change.kind is ChangeKind.RETURN_POINTER_LEVEL_CHANGED
            and _false_return_depth(change, index)
        ):
            continue
        relation = _relation(change, old, new, index)
        if relation is _Relation.SAME:
            symbol, field = change.symbol, change.field_name
            qualified = change.qualified_name
            if change.kind is ChangeKind.STRUCT_FIELD_TYPE_CHANGED:
                symbol, _, member = symbol.rpartition("::")
                field = field or member
                owner, _, leaf = (qualified or "").rpartition("::")
                if owner and leaf == member:
                    qualified = owner
            if field:
                key = (symbol, field, change.old_value, change.new_value)
                if key in stated:
                    continue
                stated.add(key)
            result.append(
                replace_with_fact_sync(
                    change,
                    effective_verdict=enum_conversion_verdict(change, old, new),
                    symbol=symbol,
                    qualified_name=qualified,
                    field_name=field,
                    kind=ChangeKind.ABI_EQUIVALENT_TYPE_CHANGED,
                    description=(
                        f"Type spelling changed between ABI-identical types: "
                        f"{change.symbol} {change.old_value} -> {change.new_value} "
                        f"(same size, alignment and register class; a source-level "
                        f"change only)"
                    ),
                )
            )
        elif (
            change.kind in _SIGNATURE_KINDS
            and (found := _qualifier_only_respelling(change, index)) is not None
        ):
            result.extend(found)
        else:
            # Old binaries keep working. The source sees another type, so the
            # finding keeps its kind and policy scores it as a source break.
            if relation is _Relation.READS_ALIKE:
                change.binary_preserved = True
                change.description += (
                    " (an old binary reads both types alike; only source code "
                    "sees the change)"
                )
            result.append(change)
    return result
