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
from collections.abc import Sequence
from dataclasses import replace
from typing import cast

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
from ..model.execution_cache import memoized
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
from .same_type_slots import ResolvedSlots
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


def _params_retyped_only(
    old_params: Sequence[Param],
    new_params: Sequence[Param],
    index: _Index,
    *,
    c_types: bool,
) -> bool:
    """Whether the parameter lists differ only in slots ABI-equal by fact.

    Requires equal length, and that at least one slot's spelling differs (a
    change with no differing spelling is not a retype and is left alone).
    """
    if len(old_params) != len(new_params) or not old_params:
        return False
    differing = False
    for old_p, new_p in zip(old_params, new_params):
        if (
            c_types
            and old_p.type != new_p.type
            and index.same_type[
                (old_p.type, new_p.type, True), old_p.type_abi_fact, new_p.type_abi_fact
            ]
        ):
            differing = True
            continue
        if old_p.kind != new_p.kind:
            return False
        if old_p.type == new_p.type:
            continue
        if not index.equal(
            compare_facts(old_p.type_abi_fact, new_p.type_abi_fact, _UNREAD_DEFAULT),
            old_p.type,
            new_p.type,
        ):
            return False
        differing = True
    return differing


def _function_retype(change: Change, index: _Index) -> bool:
    old_fn, new_fn = index.functions[change.symbol]
    if old_fn is None or new_fn is None:
        return False
    c_types = index.c_functions[change.symbol]
    if change.kind is ChangeKind.FUNC_RETURN_CHANGED:
        if old_fn.return_type == new_fn.return_type:
            return False
        if (
            c_types
            and index.same_type[
                (old_fn.return_type, new_fn.return_type, False),
                old_fn.return_type_abi_fact,
                new_fn.return_type_abi_fact,
            ]
        ):
            return True
        return index.equal(
            compare_facts(
                old_fn.return_type_abi_fact,
                new_fn.return_type_abi_fact,
                _UNREAD_DEFAULT,
            ),
            old_fn.return_type,
            new_fn.return_type,
        )
    if index.slots.hides_parameter_change(change.symbol):
        return False
    return _params_retyped_only(old_fn.params, new_fn.params, index, c_types=c_types)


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
        if index.same_type[slot, old_p.type_abi_fact, new_p.type_abi_fact]:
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


def _field_retype(
    change: Change, old: AbiSnapshot, new: AbiSnapshot, index: _Index
) -> bool:
    # TYPE_FIELD_TYPE_CHANGED names the record in ``symbol``; the DWARF layout tier's
    # STRUCT_FIELD_TYPE_CHANGED names ``record::field`` there.
    name = change.qualified_name or change.symbol
    if change.kind is ChangeKind.STRUCT_FIELD_TYPE_CHANGED and "::" in name:
        name = name.rsplit("::", 1)[0]
    old_rec: RecordType | None = old.type_by_name(name)
    new_rec: RecordType | None = new.type_by_name(name)
    if old_rec is None or new_rec is None or not change.field_name:
        return False
    old_f = index.field(old_rec, change.field_name)
    new_f = index.field(new_rec, change.field_name)
    if old_f is None or new_f is None or old_f.type == new_f.type:
        return False
    if _pointee_renamed(old_f, new_f, old, new):
        return True
    # C++ is read only at file scope and outside a template. A typedef member of
    # such a record makes the lookup ambiguous, so it proves nothing.
    file_scope = index.c_mode or all(
        (r.qualified_name or r.name).isidentifier() for r in (old_rec, new_rec)
    )
    if (
        file_scope
        and index.same_type[
            (old_f.type, new_f.type, False), old_f.type_abi_fact, new_f.type_abi_fact
        ]
    ):
        return True
    return index.equal(
        compare_facts(old_f.type_abi_fact, new_f.type_abi_fact, _UNREAD_DEFAULT),
        old_f.type,
        new_f.type,
    )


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


_Slot = tuple[str, str, bool]
_SlotFact = Fact[AbiFundamental] | None
#: A side with one of these has, or should have, an ABI fact for the slot.
_STATED = frozenset({FactStatus.PRESENT, FactStatus.PARTIAL, FactStatus.FAILED})


class _Index:
    """Per-call lookup tables, built on first use, so a pass over n changes
    stays linear: a record's fields by name, and each side's typedefs by bare
    name (a name shared by two typedefs maps to None: not one slot)."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self._fields: dict[int, dict[str, TypeField]] = {}
        self._typedefs: dict[int, dict[str, str | None]] = {}
        self._sysv_amd64: bool | None = None
        self._old = old
        self._new = new
        self.slots = ResolvedSlots(old, new)
        self._spelling_indexes: dict[int, TypedefSpellingIndex] = {}
        self._c_names: tuple[CTypeNames, CTypeNames] | None = None
        #: Whether both sides were parsed as C.
        self.c_mode = old.language_profile == new.language_profile == "c"
        #: Both sides' function for a symbol.
        self.functions = Computed(self._functions)
        #: Whether both written types of a symbol are looked up at file scope.
        self.c_functions = Computed(self._is_c_function)
        #: Tables keyed by ``(old spelling, new spelling, is a parameter)``.
        self.c_types = Computed(self._c_types)
        #: Keyed by the slot and the ABI fact of each side.
        self.same_type = Computed(self._same_type)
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

    def file_scope_typedef(self, name: str) -> bool:
        return all(self.typedef_name(s, name) == name for s in (self._old, self._new))

    def _c_types(self, slot: _Slot) -> tuple[CType, CType] | None:
        """Each side's type with its typedef names resolved on that side."""
        if self._c_names is None:
            self._c_names = CTypeNames.pair(self._old, self._new)
        before = self._c_names[0].types[slot[0], slot[2]]
        after = self._c_names[1].types[slot[1], slot[2]]
        return None if before is None or after is None else (before, after)

    def _same_type(self, key: tuple[_Slot, _SlotFact, _SlotFact]) -> bool:
        """Whether both spellings name one type and no recorded fact denies it.

        An option such as ``-mlong-double-64`` changes what one name means. A
        fact that only one side states in full leaves that open."""
        slot, old_fact, new_fact = key
        pair = self.c_types[slot]
        if pair is None or pair[0] != pair[1]:
            return False
        facts = compare_facts(old_fact, new_fact, _UNREAD_DEFAULT)
        if not facts.is_comparable or facts.degraded:
            stated = (
                f is not None and f.status in _STATED for f in (old_fact, new_fact)
            )
            return not any(stated)
        old = self._decimal_value(self._old, facts.old_value, slot[0])
        new = self._decimal_value(self._new, facts.new_value, slot[1])
        return old is None or new is None or abi_equivalent(old, new)

    def _pointer_texts(self, slot: _Slot) -> tuple[str, str] | None:
        pair = self.c_types[slot]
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


def _variable_retype(
    change: Change, old: AbiSnapshot, new: AbiSnapshot, index: _Index
) -> bool:
    old_var: Variable | None = old.var_by_mangled(change.symbol)
    new_var: Variable | None = new.var_by_mangled(change.symbol)
    if old_var is None or new_var is None or old_var.type == new_var.type:
        return False
    if (index.c_mode or not change.symbol.startswith("_Z")) and index.same_type[
        (old_var.type, new_var.type, False),
        old_var.type_abi_fact,
        new_var.type_abi_fact,
    ]:
        return True
    return index.equal_objects(
        compare_facts(old_var.type_abi_fact, new_var.type_abi_fact, _UNREAD_DEFAULT),
        old_var.type,
        new_var.type,
    )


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


def _typedef_retype(
    change: Change, old: AbiSnapshot, new: AbiSnapshot, index: _Index
) -> bool:
    if change.old_value == change.new_value:
        return False
    if (
        change.old_value
        and change.new_value
        and (index.c_mode or index.file_scope_typedef(change.symbol))
        and index.same_type[
            (change.old_value, change.new_value, False),
            _typedef_fact(old, change.symbol, index),
            _typedef_fact(new, change.symbol, index),
        ]
    ):
        return True
    return index.equal_objects(
        compare_facts(
            _typedef_fact(old, change.symbol, index),
            _typedef_fact(new, change.symbol, index),
            _UNREAD_DEFAULT,
        ),
        change.old_value,
        change.new_value,
    )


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


def _retyped(change: Change, old: AbiSnapshot, new: AbiSnapshot, index: _Index) -> bool:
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
    index = _Index(old, new)
    for change in changes:
        if _c_field_typedef_respelling(change, old, new, index):
            continue
        if (
            change.kind is ChangeKind.RETURN_POINTER_LEVEL_CHANGED
            and _false_return_depth(change, index)
        ):
            continue
        if change.kind in _RETYPE_KINDS and _retyped(change, old, new, index):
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
            and not (
                change.kind is ChangeKind.FUNC_PARAMS_CHANGED
                and index.slots.hides_parameter_change(change.symbol)
            )
        ):
            result.extend(found)
        else:
            result.append(change)
    return result
