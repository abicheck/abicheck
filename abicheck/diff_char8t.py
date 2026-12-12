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
mangling (Itanium mangling code ``Du``), changing a public parameter, return,
or field type between a char-family spelling and ``char8_t`` changes the mangled
symbol: an old binary fails to resolve it.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from .compare.call_axis_shadow import abi_of
from .compare.debug_layout_view import debug_layout_view
from .compare.template_surface import reconciled_public_function_maps
from .compare.toolchain_flags import toolchain_flag_changes
from .detector_registry import registry
from .diff_helpers import make_change
from .diff_type_spellings import iter_type_slot_changes
from .model import AbiSnapshot, Fact, FactStatus, Function
from .model.abi_fundamental import AbiFundamental, FundamentalEncoding, Indirection
from .model.call_interface import SYSV_AMD64
from .model.change import Change
from .model.change_catalog.kinds import ChangeKind

# Match char8_t as a whole word (avoid matching a substring of another ident).
_CHAR8T_RE = re.compile(r"\bchar8_t\b")


def _has_char8t(type_str: str) -> bool:
    return bool(_CHAR8T_RE.search(type_str))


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
            )
        )
    return changes


def _plain_char_encoding(
    spelling: str, fact: Fact[AbiFundamental] | None
) -> FundamentalEncoding | None:
    if fact is None or fact.status is not FactStatus.PRESENT or fact.value is None:
        return None
    if [word for word in spelling.split() if word not in {"const", "volatile"}] != [
        "char"
    ]:
        return None
    abi = fact.value
    if (
        (abi.size, abi.align, abi.lanes) == (1, 1, 0)
        and abi.indirection is Indirection.NONE
        and abi.encoding in {FundamentalEncoding.SIGNED, FundamentalEncoding.UNSIGNED}
    ):
        return abi.encoding
    return None


def _plain_char_slots(
    function: Function,
) -> Iterator[FundamentalEncoding | None]:
    yield _plain_char_encoding(function.return_type, function.return_type_abi_fact)
    for param in function.params:
        yield _plain_char_encoding(param.type, param.type_abi_fact)


@registry.detector("header_char_signedness")
def _diff_header_char_signedness(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Compare by-value plain char in matched public SysV AMD64 C functions."""
    if abi_of(old) != SYSV_AMD64 or abi_of(new) != SYSV_AMD64:
        return []
    old_functions, new_functions = reconciled_public_function_maps(old, new)
    affected: set[str] = set()
    transitions: set[tuple[str, str]] = set()
    for symbol in old_functions.keys() & new_functions.keys():
        before, after = old_functions[symbol], new_functions[symbol]
        if not (before.is_extern_c and after.is_extern_c):
            continue
        for old_sign, new_sign in zip(
            _plain_char_slots(before), _plain_char_slots(after), strict=False
        ):
            if old_sign is not None and new_sign is not None and old_sign != new_sign:
                affected.add(symbol)
                transitions.add((old_sign.value, new_sign.value))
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
