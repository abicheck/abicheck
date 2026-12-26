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

"""Header-tier enum underlying-size comparison.

``ENUM_UNDERLYING_SIZE_CHANGED`` used to come only from the DWARF layout
pass (``type_layout_diff.diff_enum_layouts``), so a headers-plus-binary
compare with no debug info read ``enum E : unsigned char`` →
``enum E : unsigned int`` on a by-value parameter as NO_CHANGE. This pass
reads the header model's ``EnumType.underlying_type`` instead.

It compares *byte sizes*, then signedness at an equal size, not spellings: a
fixed underlying type that only changes sign is
``ENUM_UNDERLYING_SIGNEDNESS_CHANGED``. ``long`` takes its size from the side's data model (4 on PE/LLP64,
the ELF pointer size otherwise, ``diff_symbols``'s own LLP64 rule); a
spelling whose size is still unknown (``wchar_t``, a typedef, a placeholder)
resolves to ``None`` and is never compared, so it cannot manufacture a break. The old/new values are
the byte sizes the DWARF pass reports, so when both tiers see the change
``finding_dedup`` collapses the pair into one finding.
"""

from __future__ import annotations

from collections.abc import Callable

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import EnumType
from ..model.execution_cache import memoized
from ..model.snapshot import AbiSnapshot
from ..model.snapshot_reliability import both_header_aware

#: Target-independent byte sizes of the integer spellings an enum's
#: underlying type can resolve to. ``long`` is in :data:`_LONG_SPELLINGS`
#: instead; ``wchar_t`` is absent (2 on Windows, 4 elsewhere, and rare).
_UNDERLYING_BYTE_SIZE: dict[str, int] = {
    **dict.fromkeys(
        ("bool", "_Bool", "char", "signed char", "unsigned char", "char8_t"), 1
    ),
    **dict.fromkeys(("int8_t", "uint8_t"), 1),
    **dict.fromkeys(
        ("short", "short int", "signed short", "unsigned short", "short unsigned int"),
        2,
    ),
    **dict.fromkeys(("char16_t", "int16_t", "uint16_t", "short signed int"), 2),
    **dict.fromkeys(
        ("int", "signed", "signed int", "unsigned", "unsigned int", "char32_t"), 4
    ),
    **dict.fromkeys(("int32_t", "uint32_t"), 4),
    **dict.fromkeys(
        ("long long", "long long int", "unsigned long long", "signed long long"), 8
    ),
    **dict.fromkeys(
        ("long long unsigned int", "long long signed int", "int64_t", "uint64_t"), 8
    ),
    **dict.fromkeys(("__int128", "unsigned __int128", "__int128 unsigned"), 16),
}
#: The ``<cstdint>`` names also spelled through ``std::``.
_UNDERLYING_BYTE_SIZE.update(
    {
        f"std::{name}": _UNDERLYING_BYTE_SIZE[name]
        for name in ("int8_t", "uint8_t", "int16_t", "uint16_t")
        + ("int32_t", "uint32_t", "int64_t", "uint64_t")
    }
)


#: The ``long`` spellings, whose size is the data model's ``long`` width.
_LONG_SPELLINGS = frozenset(
    {"long", "long int", "signed long", "long signed int", "unsigned long"}
    | {"long unsigned int", "unsigned long int"}
)


#: ``sizeof(long)`` by Mach-O slice name (``macholib``'s ``CPU_TYPE_NAMES``).
_MACHO_LONG_SIZE: dict[str, int] = {
    **dict.fromkeys(("x86_64", "arm64", "powerpc64"), 8),
    **dict.fromkeys(("i386", "arm", "powerpc"), 4),
}


def long_byte_size(snapshot: AbiSnapshot | None) -> int | None:
    """``sizeof(long)`` on *snapshot*'s target: 4 under LLP64 (PE), the ELF
    pointer size under ILP32/LP64, the Mach-O slice's word size; ``None``
    when unknown."""
    if snapshot is None:
        return None
    if getattr(snapshot, "platform", None) == "pe" or getattr(snapshot, "pe", None):
        return 4
    elf = getattr(snapshot, "elf", None)
    if elf is not None:
        return int(elf.pointer_size)
    macho = getattr(snapshot, "macho", None)
    if macho is not None or getattr(snapshot, "platform", None) == "macho":
        # The selected slice names the word size; a thin 32-bit image has a
        # 4-byte ``long``. An unknown or missing slice compares nothing.
        return _MACHO_LONG_SIZE.get(str(getattr(macho, "cpu_type", "")).lower())
    return None


@memoized(maxsize=256)
def underlying_byte_size(spelling: str, long_size: int | None = None) -> int | None:
    """The byte size of an underlying-type *spelling*, or ``None`` when it is
    not an integer spelling this table knows (*long_size* sizes ``long``)."""
    text = " ".join(spelling.replace("const", " ").replace("volatile", " ").split())
    if text in _LONG_SPELLINGS:
        return long_size
    return _UNDERLYING_BYTE_SIZE.get(text)


#: Integer spellings with an unsigned representation; every other sized one is
#: signed, except those whose sign the target or the language leaves open.
_UNSIGNED_WORDS = frozenset(
    {"unsigned", "bool", "_Bool", "char8_t", "char16_t", "char32_t"}
    | {"uint8_t", "uint16_t", "uint32_t", "uint64_t"}
)


def _is_unsigned(spelling: str) -> bool | None:
    words = set(spelling.replace("std::", "").split()) - {"const", "volatile"}
    if words == {"char"}:
        return None  # signed or unsigned by target
    return bool(words & _UNSIGNED_WORDS)


def _values(enum: EnumType) -> dict[str, int]:
    return {member.name: member.value for member in enum.members}


def _signedness_change(e_old: EnumType, e_new: EnumType) -> list[Change]:
    """A fixed underlying type that kept its size and changed its sign.

    A scoped enum's underlying type is always fixed. An unscoped one without
    ``: type`` gets a type its enumerators determine, so its sign can only move
    with them and their own findings report that. Between two unscoped enums, a
    sign that moved while every enumerator kept its value was written in the
    declaration. An enum that became scoped may have had no ``: type``: when its
    sign is the one the compiler picks for its enumerators, no value it could
    hold reads differently, and nothing shows a written type.
    """
    if not (e_old.is_scoped and e_new.is_scoped) and _values(e_old) != _values(e_new):
        return []
    old_unsigned = _is_unsigned(e_old.underlying_type)
    new_unsigned = _is_unsigned(e_new.underlying_type)
    if None in (old_unsigned, new_unsigned) or old_unsigned == new_unsigned:
        return []
    if bool(e_old.is_scoped) != bool(e_new.is_scoped):
        unscoped = e_new if e_old.is_scoped else e_old
        picked = all(value >= 0 for value in _values(unscoped).values())
        if _is_unsigned(unscoped.underlying_type) == picked:
            return []
    return [
        make_change(
            ChangeKind.ENUM_UNDERLYING_SIGNEDNESS_CHANGED,
            symbol=e_old.name,
            name=e_old.name,
            old=e_old.underlying_type,
            new=e_new.underlying_type,
        )
    ]


def enum_underlying_size_detector(
    old: AbiSnapshot, new: AbiSnapshot
) -> Callable[[EnumType, EnumType], list[Change]]:
    """The per-enum comparison for one snapshot pair, with each side's
    ``sizeof(long)`` resolved once rather than per enum. Without confirmed
    header evidence on both sides (``both_header_aware``) ``underlying_type``
    may be the ``"int"`` default. DWARF records ``is_scoped`` only for an enum
    whose type it names, so there a known ``is_scoped`` on both sides stands for
    a real spelling: its sign is compared, and its size is left to the DWARF
    layout pass."""
    header_aware = both_header_aware(old, new)
    old_long, new_long = long_byte_size(old), long_byte_size(new)

    def changes(e_old: EnumType, e_new: EnumType) -> list[Change]:
        """One ``ENUM_UNDERLYING_SIZE_CHANGED`` when both sides' underlying
        types resolve to known, different byte sizes, or the signedness
        finding at an equal size; otherwise nothing."""
        if not header_aware and None in (e_old.is_scoped, e_new.is_scoped):
            return []
        old_size = underlying_byte_size(e_old.underlying_type, old_long)
        new_size = underlying_byte_size(e_new.underlying_type, new_long)
        if old_size is None or new_size is None:
            return []
        if old_size == new_size:
            return _signedness_change(e_old, e_new)
        if not header_aware:
            return []
        return [
            make_change(
                ChangeKind.ENUM_UNDERLYING_SIZE_CHANGED,
                symbol=e_old.name,
                name=e_old.name,
                old=str(old_size),
                new=str(new_size),
            )
        ]

    return changes
