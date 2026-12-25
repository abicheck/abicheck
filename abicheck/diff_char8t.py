# Copyright 2026 Nikolay Petrov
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

"""Detect public char-family changes in C and C++ headers.

C++20 introduced ``char8_t`` as a distinct type (not an alias for ``char`` or
``unsigned char``). Because it participates in overload resolution and name
mangling (Itanium mangling code ``Du``), changing a public parameter between a
char-family spelling and ``char8_t`` changes the mangled symbol: an old binary
fails to resolve it. A result or a data member is in no symbol, and ``char8_t``
is laid out as ``unsigned char`` ([basic.fundamental]/9), so there the change
reaches sources only (:func:`_grade`).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from .compare.c_value_slots import has_nested_c_value_type
from .compare.call_axis_shadow import abi_of
from .compare.debug_layout_view import debug_layout_view
from .compare.public_surface import reconciled_variable_surfaces
from .compare.template_surface import reconciled_public_function_maps
from .compare.toolchain_flags import toolchain_flag_changes
from .compare.typedef_spelling_keys import (
    TypedefSpellingIndex,
    resolves_to_unqualified_type,
    typedef_spelling_index,
)
from .detector_registry import registry
from .diff_helpers import build_type_map, lookup_matched_type, make_change
from .diff_type_spellings import TypeSlotChange, iter_type_slot_changes
from .model import AbiSnapshot, Fact, FactStatus, Function
from .model.abi_fundamental import AbiFundamental, FundamentalEncoding, Indirection
from .model.call_interface import SYSV_AMD64
from .model.change import Change
from .model.change_catalog.kinds import ChangeKind
from .model.change_catalog.registry import Verdict
from .model.surface_facts import is_binary_exported, is_header_declared
from .surface_graph import build_surface_graph

# Match char8_t as a whole word (avoid matching a substring of another ident).
_CHAR8T_RE = re.compile(r"\bchar8_t\b")
_PLAIN_CHAR = frozenset({"char"})


def _has_char8t(type_str: str) -> bool:
    return bool(_CHAR8T_RE.search(type_str))


def _grade(slot: TypeSlotChange) -> dict[str, Any]:
    """What the change does where no symbol holds the type.

    ``char8_t *`` and ``unsigned char *`` do not convert, so a source that
    keeps the pointer, the reference or the template instance is rejected. The
    character itself converts: an overload or a deduced type may still change.
    A changed sign (``char`` on x86) is the layout detectors' finding."""
    if slot.slot.startswith("parameter"):
        return {}
    compound = any(c in slot.old_type + slot.new_type for c in "*&[<(")
    return {
        "effective_verdict": (
            Verdict.API_BREAK if compound else Verdict.COMPATIBLE_WITH_RISK
        ),
        "modulation_rule": "char8t_migration.not_in_the_symbol",
        "modulation_reason": (
            f"The {slot.slot} is part of no symbol, and char8_t has the "
            "representation of unsigned char."
        ),
    }


@registry.detector("char8t_migration")
def _diff_char8t(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Detect a public type slot migrating between a char family and char8_t."""
    changes: list[Change] = []
    for ch in iter_type_slot_changes(old, new):
        old_c8 = _has_char8t(ch.old_type)
        new_c8 = _has_char8t(ch.new_type)
        # Fire only when char8_t is involved on exactly one side (a migration).
        if old_c8 == new_c8:
            continue
        direction = "char-family → char8_t" if new_c8 else "char8_t → char-family"
        changes.append(
            make_change(
                ChangeKind.CHAR8T_MIGRATION,
                symbol=ch.symbol,
                entity_discriminator=ch.owner,
                name=f"{ch.slot} of '{ch.symbol}'",
                detail=direction,
                old=ch.old_type,
                new=ch.new_type,
                **_grade(ch),
            )
        )
    return changes


def _plain_char_encoding(
    spelling: str,
    fact: Fact[AbiFundamental] | None,
    snapshot: AbiSnapshot,
    aliases: TypedefSpellingIndex,
) -> FundamentalEncoding | None:
    if fact is None or fact.status is not FactStatus.PRESENT or fact.value is None:
        return None
    abi = fact.value
    if (
        (abi.size, abi.align, abi.lanes) == (1, 1, 0)
        and abi.indirection is Indirection.NONE
        and abi.encoding in {FundamentalEncoding.SIGNED, FundamentalEncoding.UNSIGNED}
    ):
        return (
            abi.encoding
            if resolves_to_unqualified_type(spelling, "char", snapshot, aliases)
            else None
        )
    return None


def _plain_char_data_encoding(
    spelling: str,
    fact: Fact[AbiFundamental] | None,
    snapshot: AbiSnapshot,
    aliases: TypedefSpellingIndex,
) -> FundamentalEncoding | None:
    if direct := _plain_char_encoding(spelling, fact, snapshot, aliases):
        return direct
    observed = (snapshot.ast_toolchain or {}).get("sysv_plain_char_encoding")
    if observed not in {FundamentalEncoding.SIGNED, FundamentalEncoding.UNSIGNED}:
        return None
    if has_nested_c_value_type(spelling, snapshot, aliases, _PLAIN_CHAR):
        return FundamentalEncoding(observed)
    return None


def _plain_char_slots(
    function: Function, snapshot: AbiSnapshot, aliases: TypedefSpellingIndex
) -> Iterator[FundamentalEncoding | None]:
    yield _plain_char_data_encoding(
        function.return_type, function.return_type_abi_fact, snapshot, aliases
    )
    for param in function.params:
        yield _plain_char_data_encoding(
            param.type, param.type_abi_fact, snapshot, aliases
        )


def _plain_char_field_changes(
    old: AbiSnapshot,
    new: AbiSnapshot,
    old_aliases: TypedefSpellingIndex,
    new_aliases: TypedefSpellingIndex,
) -> Iterator[tuple[str, str, FundamentalEncoding, FundamentalEncoding]]:
    old_records = build_type_map(old.declarations.types)
    new_records = build_type_map(new.declarations.types)
    for before in old_records.values():
        after = lookup_matched_type(old_records, new_records, before)
        if after is None:
            continue
        new_fields = {field.name: field for field in after.fields if field.name}
        for old_field in before.fields:
            new_field = new_fields.get(old_field.name)
            if new_field is None:
                continue
            old_sign = _plain_char_data_encoding(
                old_field.type, old_field.type_abi_fact, old, old_aliases
            )
            new_sign = _plain_char_data_encoding(
                new_field.type, new_field.type_abi_fact, new, new_aliases
            )
            if old_sign is not None and new_sign is not None and old_sign != new_sign:
                yield before.name, after.name, old_sign, new_sign


@registry.detector("header_char_signedness")
def _diff_header_char_signedness(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Compare plain char in matched public SysV AMD64 C functions and objects."""
    if abi_of(old) != SYSV_AMD64 or abi_of(new) != SYSV_AMD64:
        return []
    old_functions, new_functions = reconciled_public_function_maps(old, new)
    old_aliases, new_aliases = typedef_spelling_index(old), typedef_spelling_index(new)
    affected: set[str] = set()
    transitions: set[tuple[str, str]] = set()
    c_roots: dict[str, tuple[str, str]] = {}

    def track(
        symbol: str,
        old_sign: FundamentalEncoding | None,
        new_sign: FundamentalEncoding | None,
    ) -> None:
        if old_sign is not None and new_sign is not None and old_sign != new_sign:
            affected.add(symbol)
            transitions.add((old_sign.value, new_sign.value))

    for symbol in old_functions.keys() & new_functions.keys():
        before, after = old_functions[symbol], new_functions[symbol]
        if not (before.is_extern_c and after.is_extern_c):
            continue
        c_roots[symbol] = before.name, after.name
        for old_sign, new_sign in zip(
            _plain_char_slots(before, old, old_aliases),
            _plain_char_slots(after, new, new_aliases),
            strict=False,
        ):
            track(symbol, old_sign, new_sign)
    old_variables, new_variables = reconciled_variable_surfaces(old, new)
    for symbol in old_variables.keys() & new_variables.keys():
        old_variable, new_variable = old_variables[symbol], new_variables[symbol]
        if not all(
            v.name == v.mangled and is_header_declared(v) and is_binary_exported(v)
            for v in (old_variable, new_variable)
        ):
            continue
        c_roots[symbol] = old_variable.name, new_variable.name
        track(
            symbol,
            _plain_char_data_encoding(
                old_variable.type, old_variable.type_abi_fact, old, old_aliases
            ),
            _plain_char_data_encoding(
                new_variable.type, new_variable.type_abi_fact, new, new_aliases
            ),
        )
    fields = list(_plain_char_field_changes(old, new, old_aliases, new_aliases))
    if fields and c_roots:
        old_graph, new_graph = build_surface_graph(old), build_surface_graph(new)
        for symbol, (old_name, new_name) in c_roots.items():
            old_reached = old_graph.reachable_types(old_name)
            new_reached = new_graph.reachable_types(new_name)
            for old_record, new_record, old_sign, new_sign in fields:
                if old_record in old_reached and new_record in new_reached:
                    track(symbol, old_sign, new_sign)
    if not affected:
        return []

    kind = ChangeKind.CHAR_SIGNEDNESS_CHANGED
    old_debug, new_debug = debug_layout_view(old), debug_layout_view(new)
    if (
        old_debug.advanced_collected
        and new_debug.advanced_collected
        and any(
            row[0] == kind.value
            for row in toolchain_flag_changes(old_debug.advanced, new_debug.advanced)
        )
    ):
        return []

    old_signs, new_signs = zip(*sorted(transitions), strict=True)
    detail = ", ".join(f"{before} → {after}" for before, after in sorted(transitions))
    return [
        make_change(
            ChangeKind.CHAR_SIGNEDNESS_CHANGED,
            symbol="<char>",
            description=f"Plain char signedness changed in public headers: {detail}",
            old=", ".join(old_signs),
            new=", ".join(new_signs),
            affected_symbols=sorted(affected),
        )
    ]
