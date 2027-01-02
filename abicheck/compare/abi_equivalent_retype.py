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
Elsewhere a name's meaning depends on a scope that the spelling does not state.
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

import re
from enum import IntEnum

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function, Variable
from ..model.entities import RecordType, TypeField
from ..model.execution_cache import memoized
from ..model.fact import replace_with_fact_sync
from ..model.snapshot import AbiSnapshot
from .c_enum_callback import compatible_enum_callback
from .c_fixed_array_spelling import equivalent_c_complex_arrays
from .cxx_type_identity import FILE_SCOPE, UNSCOPED, Scope
from .enum_conversion import enum_conversion_verdict
from .fact_comparison import compare_facts
from .parameter_facts import (
    ParameterView,
    pointee_qualifier_changes,
    return_pointee_qualifier_changes,
)
from .parameter_order import reordered
from .same_type_slots import ResolvedSlots
from .slot_types import UNREAD_DEFAULT, SlotPair, SlotTypes, Written
from .typedef_respelling import respelled_typedef_positions
from .typedef_type_identity import pointer_depth

__all__ = ["refine_abi_equivalent_retypes"]

_RETYPE_KINDS = frozenset(
    {
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
        ChangeKind.FUNC_RETURN_CHANGED,
        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
        # A union names its alternatives as a struct does its fields.
        ChangeKind.UNION_FIELD_TYPE_CHANGED,
        # The DWARF layout tier's spelling of a field retype (type_layout_diff):
        # its change names the record and the field the same way.
        ChangeKind.STRUCT_FIELD_TYPE_CHANGED,
        ChangeKind.VAR_TYPE_CHANGED,
        ChangeKind.TYPEDEF_BASE_CHANGED,
    }
)

_TEMPLATE_KINDS = frozenset(
    {ChangeKind.TEMPLATE_PARAM_TYPE_CHANGED, ChangeKind.TEMPLATE_RETURN_TYPE_CHANGED}
)

#: Every kind this pass can re-kind, replace or drop.
_REFINED_KINDS = (
    _RETYPE_KINDS
    | _TEMPLATE_KINDS
    | {ChangeKind.RETURN_POINTER_LEVEL_CHANGED, ChangeKind.FUNC_ADDED}
)

_SIGNATURE_KINDS = frozenset(
    {ChangeKind.FUNC_PARAMS_CHANGED, ChangeKind.FUNC_RETURN_CHANGED}
)


_PARAMETER_KINDS = frozenset(
    {ChangeKind.FUNC_PARAMS_CHANGED, ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED}
)


class _Slot(IntEnum):
    """What a changed spelling says about the type behind it, weakest first."""

    #: Two types in source, one reading for an old binary.
    READS_ALIKE = 1
    #: Two types with identical ABI facts.
    EQUIVALENT = 2
    #: Another spelling of the same type: nothing about the slot changed.
    SAME = 3


def _value_slot(value: TypeField | Variable) -> Written:
    return Written(value.type, value.type_abi_fact, value.type_identities_fact)


def _alike(slot: SlotPair | None, index: SlotTypes) -> _Slot | None:
    alike = slot is not None and index.reads_alike[slot]
    return _Slot.READS_ALIKE if alike else None


def _params_retyped(
    old_fn: Function, new_fn: Function, index: SlotTypes, symbol: str
) -> _Slot | None:
    """The weakest relation among the slots whose spelling differs.

    Requires equal length, and that at least one slot's spelling differs (a
    change with no differing spelling is not a retype and is left alone).
    """
    old_params, new_params = old_fn.params, new_fn.params
    if len(old_params) != len(new_params) or not old_params:
        return None
    if reordered(old_params, new_params):
        return None
    slots = index.parameters[symbol]
    vouched: frozenset[int] | None = None
    found: list[_Slot] = []
    for at, (old_p, new_p) in enumerate(zip(old_params, new_params)):
        if old_p.type != new_p.type:
            if index.same[slots[at]]:
                found.append(_Slot.SAME)
                continue
            if vouched is None:
                vouched = respelled_typedef_positions(
                    symbol,
                    tuple(p.type for p in old_params),
                    tuple(p.type for p in new_params),
                )
            if at in vouched:
                found.append(_Slot.SAME)
                continue
        if old_p.kind != new_p.kind:
            return None
        if old_p.type == new_p.type:
            continue
        facts = compare_facts(old_p.type_abi_fact, new_p.type_abi_fact, UNREAD_DEFAULT)
        if index.equal(facts, old_p.type, new_p.type):
            found.append(_Slot.EQUIVALENT)
        elif index.reads_alike[slots[at]]:
            found.append(_Slot.READS_ALIKE)
        else:
            return None
    return min(found, default=None)


def _function_retype(change: Change, index: SlotTypes) -> _Slot | None:
    old_fn, new_fn = index.functions[change.symbol]
    if old_fn is None or new_fn is None or not index.other_slots_agree[change.symbol]:
        return None
    if change.kind is not ChangeKind.FUNC_RETURN_CHANGED:
        return _params_retyped(old_fn, new_fn, index, change.symbol)
    if old_fn.return_type == new_fn.return_type:
        return None
    returned = index.returned[change.symbol]
    if returned is not None and index.same[returned]:
        return _Slot.SAME
    facts = compare_facts(
        old_fn.return_type_abi_fact, new_fn.return_type_abi_fact, UNREAD_DEFAULT
    )
    if index.equal(facts, old_fn.return_type, new_fn.return_type):
        return _Slot.EQUIVALENT
    return _alike(returned, index)


def _template_respelling(change: Change, index: SlotTypes) -> bool:
    """Whether a changed template argument is another spelling of the old one."""
    old_fn, new_fn = index.functions[change.symbol]
    if old_fn is None or new_fn is None:
        return False
    returned = change.kind is ChangeKind.TEMPLATE_RETURN_TYPE_CHANGED
    result = index.returned[change.symbol]
    pairs = index.parameters[change.symbol] if not returned else (result,)
    written = {
        at: pair
        for at, pair in enumerate(pairs)
        if pair is not None
        and pair.old.spelling == change.old_value
        and pair.new.spelling == change.new_value
    }
    left = {at for at, pair in written.items() if not index.same[pair]}
    if left and not returned:
        left -= respelled_typedef_positions(
            change.symbol,
            tuple(p.type for p in old_fn.params),
            tuple(p.type for p in new_fn.params),
        )
    return bool(written) and not left


def _qualifier_only_respelling(change: Change, index: SlotTypes) -> list[Change] | None:
    """The qualifier findings that replace a signature change made only of
    typedef respellings and qualifiers behind a pointer; ``None`` otherwise.

    An empty list means that the parameter detector reports all of them."""
    old_fn, new_fn = index.functions[change.symbol]
    scope = index.scopes[change.symbol]
    if old_fn is None or new_fn is None or scope not in UNSCOPED:
        return None
    name = change.demangled_symbol or old_fn.name
    if change.kind is ChangeKind.FUNC_RETURN_CHANGED:
        returned = index.returned[change.symbol]
        texts = None if returned is None else index.pointer_texts[returned]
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
    for old_p, new_p, slot in zip(
        old_fn.params, new_fn.params, index.parameters[change.symbol]
    ):
        if old_p.type == new_p.type or index.same[slot]:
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


def _false_return_depth(change: Change, index: SlotTypes) -> bool:
    """A return depth counted on an unresolved alias (clang) is no change.

    An unresolved alias can only hide levels. A recorded depth above that of
    the resolved spelling has another cause, and the finding stays.
    """
    old_fn, new_fn = index.functions[change.symbol]
    if old_fn is None or new_fn is None:
        return False
    returned = index.returned[change.symbol]
    pair = None if returned is None else index.types[returned]
    if pair is None:
        return False
    depth = pointer_depth(pair[0])
    return depth == pointer_depth(pair[1]) and depth >= max(
        old_fn.return_pointer_depth, new_fn.return_pointer_depth
    )


def _field_retype(
    change: Change, old: AbiSnapshot, new: AbiSnapshot, index: SlotTypes
) -> _Slot | None:
    # TYPE_FIELD_TYPE_CHANGED names the record in ``symbol``; the DWARF layout tier's
    # STRUCT_FIELD_TYPE_CHANGED names ``record::field`` there.
    name = change.qualified_name or change.symbol
    if change.kind is ChangeKind.STRUCT_FIELD_TYPE_CHANGED and "::" in name:
        name = name.rsplit("::", 1)[0]
    old_rec: RecordType | None = old.type_by_name(name)
    new_rec: RecordType | None = new.type_by_name(name)
    if old_rec is None or new_rec is None or not change.field_name:
        return None
    old_f = index.field(old_rec, change.field_name)
    new_f = index.field(new_rec, change.field_name)
    if old_f is None or new_f is None or old_f.type == new_f.type:
        return None
    if _pointee_renamed(old_f, new_f, old, new):
        return _Slot.EQUIVALENT
    old_slot, new_slot = _value_slot(old_f), _value_slot(new_f)
    owner = old_rec.qualified_name or old_rec.name
    scope = FILE_SCOPE if index.c_mode else Scope(owner, "<" in owner)
    slot = SlotPair(old_slot, new_slot, scope)
    if index.same[slot]:
        return _Slot.SAME
    facts = compare_facts(old_f.type_abi_fact, new_f.type_abi_fact, UNREAD_DEFAULT)
    if index.equal(facts, old_f.type, new_f.type):
        return _Slot.EQUIVALENT
    return _alike(slot, index)


_TOKEN = re.compile(r"[A-Za-z_][\w:]*|&&|&|\*|\S")
_QUALIFIERS = frozenset({"const", "volatile"})
_TAGS = frozenset({"struct", "class", "union"})
_INDIRECTIONS = frozenset({"*", "&", "&&"})


@memoized(maxsize=4096)
def _split_indirect(spelling: str) -> tuple[str, str] | None:
    """(pointee name, normalized shape) of a pointer/reference spelling.

    Tokenized rather than matched by one regex: a repeated alternation of
    ``&&`` and ``&`` backtracks exponentially on a long ``&&`` run.
    """
    tokens = _TOKEN.findall(spelling)
    lead: list[str] = []
    i = 0
    while i < len(tokens) and tokens[i] in _QUALIFIERS:
        lead.append(tokens[i])
        i += 1
    if i < len(tokens) and tokens[i] in _TAGS:
        i += 1
    if i >= len(tokens) or not re.fullmatch(r"[A-Za-z_][\w:]*", tokens[i]):
        return None
    name = tokens[i]
    if name in _QUALIFIERS or name in _TAGS:
        return None
    tail = tokens[i + 1 :]
    if any(tok not in _INDIRECTIONS and tok not in _QUALIFIERS for tok in tail):
        return None
    shape = lead + tail
    if not any(tok in _INDIRECTIONS for tok in shape):
        return None
    return name, " ".join(shape)


def _same_layout(a: RecordType, b: RecordType) -> bool:
    if a.is_opaque and b.is_opaque:
        return True
    if a.size_bits is None or a.size_bits != b.size_bits:
        return False
    if a.alignment_bits != b.alignment_bits or len(a.fields) != len(b.fields):
        return False
    return all(
        fa.offset_bits is not None
        and fa.offset_bits == fb.offset_bits
        and fa.bitfield_bits == fb.bitfield_bits
        for fa, fb in zip(a.fields, b.fields)
    )


def _pointee_renamed(
    old_f: TypeField, new_f: TypeField, old: AbiSnapshot, new: AbiSnapshot
) -> bool:
    """Whether a pointer/reference field's pointee record was only renamed."""
    if old_f.offset_bits is None or old_f.offset_bits != new_f.offset_bits:
        return False
    if old_f.is_bitfield or new_f.is_bitfield:
        return False
    o, n = _split_indirect(old_f.type), _split_indirect(new_f.type)
    if o is None or n is None or o[1] != n[1] or o[0] == n[0]:
        return False
    old_pointee, new_pointee = old.type_by_name(o[0]), new.type_by_name(n[0])
    if old_pointee is None or new_pointee is None:
        return False
    if new.type_by_name(o[0]) is not None or old.type_by_name(n[0]) is not None:
        return False
    return _same_layout(old_pointee, new_pointee)


def _variable_retype(
    change: Change, old: AbiSnapshot, new: AbiSnapshot, index: SlotTypes
) -> _Slot | None:
    old_var: Variable | None = old.var_by_mangled(change.symbol)
    new_var: Variable | None = new.var_by_mangled(change.symbol)
    if old_var is None or new_var is None or old_var.type == new_var.type:
        return None
    old_slot, new_slot = _value_slot(old_var), _value_slot(new_var)
    slot = SlotPair(old_slot, new_slot, index.scopes[change.symbol])
    if index.same[slot]:
        return _Slot.SAME
    facts = compare_facts(old_var.type_abi_fact, new_var.type_abi_fact, UNREAD_DEFAULT)
    if index.equal_objects(facts, old_var.type, new_var.type):
        return _Slot.EQUIVALENT
    if index.storage_alike(slot):
        return _Slot.READS_ALIKE
    return _alike(slot, index)


def _typedef_retype(
    change: Change, old: AbiSnapshot, new: AbiSnapshot, index: SlotTypes
) -> _Slot | None:
    if change.old_value == change.new_value:
        return None
    # A bare name shared by two typedefs is not one slot, so it reads no fact
    # and names no scope.
    keys = [index.typedef_name(side, change.symbol) for side in (old, new)]
    old_slot, new_slot = (
        Written(text, (side.typedef_abi_facts or {}).get(key or ""))
        for text, side, key in zip(
            (change.old_value, change.new_value), (old, new), keys
        )
    )
    slot = None
    if change.old_value and change.new_value and keys[0] and keys[0] == keys[1]:
        owner = keys[0].rpartition("::")[0]
        scope = FILE_SCOPE if index.c_mode else Scope(owner, "<" in owner)
        slot = SlotPair(old_slot, new_slot, scope)
    elif index.c_mode:
        slot = SlotPair(old_slot, new_slot, FILE_SCOPE)
    if slot is not None and index.same[slot]:
        return _Slot.SAME
    if (
        slot is not None
        and keys[0]
        and keys[0] == keys[1]
        and compatible_enum_callback(slot, index, old, new)
    ):
        return _Slot.EQUIVALENT
    facts = compare_facts(old_slot.abi, new_slot.abi, UNREAD_DEFAULT)
    if index.equal_objects(facts, change.old_value, change.new_value):
        return _Slot.EQUIVALENT
    if index.storage_alike(slot):
        return _Slot.READS_ALIKE
    return _alike(slot, index)


def _c_record_field_target(
    snap: AbiSnapshot, change: Change, index: SlotTypes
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
    change: Change, old: AbiSnapshot, new: AbiSnapshot, index: SlotTypes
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


def _retyped(
    change: Change, old: AbiSnapshot, new: AbiSnapshot, index: SlotTypes
) -> _Slot | None:
    if change.kind is ChangeKind.TYPEDEF_BASE_CHANGED:
        return _typedef_retype(change, old, new, index)
    if change.kind in (
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
        ChangeKind.FUNC_RETURN_CHANGED,
    ):
        return _function_retype(change, index)
    if change.kind in (
        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
        ChangeKind.UNION_FIELD_TYPE_CHANGED,
        ChangeKind.STRUCT_FIELD_TYPE_CHANGED,
    ):
        return _field_retype(change, old, new, index)
    return _variable_retype(change, old, new, index)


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
    index = SlotTypes(old, new)
    resolved = ResolvedSlots(old, new)
    for change in changes:
        if change.kind in _PARAMETER_KINDS and resolved.hides_parameter_change(
            change.symbol
        ):
            # Another parameter kept its spelling and changed its type.
            result.append(change)
            continue
        if _c_field_typedef_respelling(change, old, new, index):
            continue
        if (
            change.kind is ChangeKind.RETURN_POINTER_LEVEL_CHANGED
            and _false_return_depth(change, index)
        ):
            continue
        if change.kind in _TEMPLATE_KINDS and _template_respelling(change, index):
            continue
        slot = (
            _retyped(change, old, new, index) if change.kind in _RETYPE_KINDS else None
        )
        if slot is _Slot.SAME:
            continue
        if slot is _Slot.EQUIVALENT:
            symbol, field = change.symbol, change.field_name
            qualified = change.qualified_name
            if change.kind is ChangeKind.STRUCT_FIELD_TYPE_CHANGED:
                symbol, _, member = symbol.rpartition("::")
                field = field or member
                owner, _, leaf = (qualified or "").rpartition("::")
                if owner and leaf == member:
                    qualified = owner
            if field:
                key = (qualified or symbol, field, change.old_value, change.new_value)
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
            if slot is _Slot.READS_ALIKE:
                change.binary_preserved = True
                change.description += (
                    " (an old binary reads both types alike; only source code "
                    "sees the change)"
                )
            result.append(change)
    return result
