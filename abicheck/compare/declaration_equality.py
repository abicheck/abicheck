# SPDX-License-Identifier: Apache-2.0
"""Whether two declarations under different qualified names say the same.

A name can go on compiling while it names another declaration: a class that
moved and left a using-declaration behind, a version namespace that took over
from the one before it. Every caller of the old declaration is served by the
new one only when the two are declared alike, so the answer here is *no* for
every fact that differs and for every fact one side did not record.
"""

from __future__ import annotations

import dataclasses
import json
import re
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from ..demangle import demangle_batch
from ..model import source_name_table as keys
from ..model.availability import FactStatus
from ..model.fact import Fact
from ..model.surface_facts import is_binary_exported
from .declared_scopes import function_name

if TYPE_CHECKING:
    from ..model import AbiSnapshot, EnumType, Function, RecordType, Variable

__all__ = [
    "renamer",
    "same_class_rows",
    "same_enum",
    "same_function",
    "same_record",
    "same_variable",
]

Spell = Callable[[str], str]

#: What a declaration is called, where it stands and how it was read.
_IDENTITY = frozenset(
    {
        "name", "mangled", "qualified_name", "qualified_name_fact",
        "source_location", "source_header", "source_header_fact", "origin",
        "entity_id", "ownership_fact", "visibility", "elf_visibility",
        "elf_binding", "elf_binding_fact", "declared_in_headers_fact",
        "in_public_contract_fact", "binary_exported_fact", "module_export",
        "declared_extern_c",
    }
)  # fmt: skip
#: A deprecation only warns, and is compared for a type under its new name.
_WARNS = frozenset({"deprecated", "deprecated_fact"})
_INLINE = frozenset({"is_inline", "is_inline_fact"})
_DISPATCH = frozenset(
    {
        "is_virtual", "is_virtual_fact", "vtable_index", "vtable_index_fact",
        "is_final", "is_final_fact",
    }
)  # fmt: skip
#: What the layout, vtable and member detectors compare for a type they find
#: under its new name, with their own grades.
_MEASURED_RECORD = frozenset(
    {
        "size_bits", "alignment_bits", "fields", "bases_fact",
        "virtual_bases_fact", "vtable_fact", "vptr_offset_bits_fact",
        "base_offsets", "is_final", "is_final_fact", "is_abstract",
        "is_abstract_fact", "data_size_bits", "data_size_bits_fact", "kind",
        "is_union",
    }
)  # fmt: skip
_SYMBOL = re.compile(r"\b_Z\w+")


def renamer(names: Mapping[str, str]) -> Spell:
    """Reads each qualified name of *names* as the one it stands for."""
    if not names:
        return lambda text: text
    pattern = re.compile(
        r"(?<!\w)(?<!\w::)(?:"
        + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
        + r")(?!\w)"
    )
    return lambda text: pattern.sub(lambda match: names[match[0]], text)


def _plain(value: Any, spell: Spell, skip: frozenset[str]) -> object:
    """*value* as comparable data, without the fields *skip* names. What a
    member of it is called is part of it."""
    if isinstance(value, str):
        return spell(value)
    if isinstance(value, Fact):
        if value.status is FactStatus.NOT_COLLECTED:
            return None  # a stored snapshot states what a fresh one leaves out
        return value.status, _plain(value.value, spell, skip)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            f.name: _plain(getattr(value, f.name), spell, skip - {"name"})
            for f in dataclasses.fields(value)
            if f.name not in skip
        }
    if isinstance(value, Mapping):
        return {
            _plain(k, spell, skip): _plain(v, spell, skip) for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_plain(item, spell, skip) for item in value]
    return value


def same_function(
    before: Function,
    after: Function,
    tables: tuple[Mapping[str, str] | None, Mapping[str, str] | None],
    spell_old: Spell,
    spell_new: Spell,
    *,
    any_dispatch: bool = False,
) -> bool:
    """Whether every call of *before* compiles and links against *after*.

    *tables* hold each side's source names. With *any_dispatch* the second may
    be virtual where the first is not: the call is written the same way."""
    skip = _IDENTITY | _WARNS | _INLINE | (_DISPATCH if any_dispatch else frozenset())
    # A definition the caller compiled itself needs one there or an export.
    if before.is_inline and not after.is_inline and not is_binary_exported(after):
        return False
    if is_binary_exported(before) and not (
        is_binary_exported(after) or after.is_inline
    ):
        return False
    # The names of parameters mean nothing to a call.
    named = [
        dataclasses.replace(
            f, params=[dataclasses.replace(p, name="") for p in f.params]
        )
        for f in (before, after)
    ]
    was, now = (
        (table or {}).get(keys.ATTRIBUTES + f.mangled)
        for table, f in zip(tables, (before, after))
    )
    return was == now and _plain(named[0], spell_old, skip) == _plain(
        named[1], spell_new, skip
    )


def _slots_spelled(record: RecordType) -> RecordType:
    """*record* with its virtual functions as a caller names them: a symbol
    holds the namespace of the class, which the two need not share."""
    fact = record.vtable_fact
    if fact is None or not fact.value:
        return record
    symbols = demangle_batch(fact.value)
    slots = [symbols.get(slot) or slot for slot in fact.value]
    return dataclasses.replace(
        record, vtable_fact=dataclasses.replace(fact, value=slots)
    )


def same_record(
    before: RecordType, after: RecordType, spell_old: Spell, spell_new: Spell,
    *, measured: bool,
) -> bool:  # fmt: skip
    """Whether two class definitions agree. With *measured* the facts that the
    detectors compare for a type found under another name are left to them."""
    skip = _IDENTITY | _WARNS
    # CastXML asks clang for these two only where a header's text calls for it.
    # Triviality for calls follows from the copy, move and destroy members,
    # which are compared as functions, and no text befriends no template.
    if before.trivial_for_calls is None or after.trivial_for_calls is None:
        skip |= {"trivial_for_calls"}
    if not before.cxx_friend_templates and not after.cxx_friend_templates:
        skip |= {"cxx_friend_templates"}
    if not measured:
        before, after = _slots_spelled(before), _slots_spelled(after)
        return _plain(before, spell_old, skip) == _plain(after, spell_new, skip)
    skip |= _MEASURED_RECORD
    fields = {f.name: f for f in after.fields}
    return _plain(before, spell_old, skip) == _plain(after, spell_new, skip) and all(
        # The members are paired by name; a missing one is theirs to report.
        (peer := fields.get(f.name)) is None or f.access == peer.access
        for f in before.fields
    )


def same_enum(before: EnumType, after: EnumType) -> bool:
    """Whether *after* has every enumerator of *before*, with its value, and
    the same type otherwise."""
    skip = _IDENTITY | _WARNS | {"members"}
    values = {m.name: m.value for m in after.members}

    def same(text: str) -> str:
        return text

    return all(
        m.name in values and values[m.name] == m.value for m in before.members
    ) and bool(_plain(before, same, skip) == _plain(after, same, skip))


def same_variable(
    before: Variable, after: Variable, spell_old: Spell, spell_new: Spell
) -> bool:
    if is_binary_exported(before) and not is_binary_exported(after):
        return False
    skip = _IDENTITY | _WARNS
    return bool(_plain(before, spell_old, skip) == _plain(after, spell_new, skip))


#: The rows that say how a class can be used, keyed by its qualified name.
_CLASS_ROWS = (
    keys.SPECIAL_MEMBERS,
    keys.TEMPLATE_SPECIAL_MEMBERS,
    keys.NONPUBLIC_BASES,
    keys.FRIEND_CLASS,
    keys.USING,
    keys.HIDDEN,
    keys.DELETED,
)


def same_class_rows(
    old: AbiSnapshot, new: AbiSnapshot, before: str, after: str,
    spell_old: Spell, spell_new: Spell,
) -> bool:  # fmt: skip
    """Whether the headers say the same of class *before* and class *after*
    in the facts no record holds."""

    def rows(snap: AbiSnapshot, name: str, spell: Spell) -> dict[str, str]:
        table = snap.cxx_source_names or {}
        member = re.compile(rf"{re.escape(name)}(?!\w)")
        return {
            f"{family}{member.sub('', key, count=1)}": _SYMBOL.sub("", spell(value))
            for family in _CLASS_ROWS
            for key, value in keys.family_rows(table, family).items()
            if member.match(key)
        }

    was, now = rows(old, before, spell_old), rows(new, after, spell_new)

    def as_generated(row: str) -> bool:
        """CastXML's reader asks clang for special members only where a header
        calls for it. The side without *row* has the members as functions; a
        deleted one is in neither."""
        if not row.startswith(keys.SPECIAL_MEMBERS) or (row in was and row in now):
            return False
        stated = json.loads(was.get(row) or now.get(row) or "{}")
        snap, owner = (new, after) if row in was else (old, before)
        owner += row[len(keys.SPECIAL_MEMBERS) :]
        generated = sum(
            f.is_compiler_generated is True
            and function_name(f).rpartition("::")[0] == owner
            for f in snap.declarations.functions
        )
        return set(stated.values()) <= {"implicit"} and len(stated) == generated

    return all(
        was.get(row) == now.get(row) or as_generated(row)
        for row in was.keys() | now.keys()
    )
