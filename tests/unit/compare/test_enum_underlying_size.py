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

"""Header-tier ``ENUM_UNDERLYING_SIZE_CHANGED``.

Bug class ``evidence.header_observable_fact_compared_only_from_debug_info``:
the enum underlying size was compared only by the DWARF layout pass, so a
headers-plus-binary compare without debug info read a widened by-value enum
as NO_CHANGE although the header model carried both spellings.

The oracle is :mod:`ctypes` (the host C ABI's own sizes), never the table
under test, over every pair of target-independent integer spellings.
"""

from __future__ import annotations

import ctypes
import itertools

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import Verdict
from abicheck.compare.enum_underlying import underlying_byte_size
from abicheck.elf_metadata import ElfMetadata
from abicheck.model.declarations import Function, Param
from abicheck.model.entities import EnumMember, EnumType, RecordType, TypeField
from abicheck.model.snapshot import AbiSnapshot

#: spelling -> the host C ABI's size for it.
_ORACLE: dict[str, int] = {
    "unsigned char": ctypes.sizeof(ctypes.c_ubyte),
    "signed char": ctypes.sizeof(ctypes.c_byte),
    "uint8_t": ctypes.sizeof(ctypes.c_uint8),
    "short": ctypes.sizeof(ctypes.c_short),
    "unsigned short": ctypes.sizeof(ctypes.c_ushort),
    "int16_t": ctypes.sizeof(ctypes.c_int16),
    "int": ctypes.sizeof(ctypes.c_int),
    "unsigned int": ctypes.sizeof(ctypes.c_uint),
    "std::uint32_t": ctypes.sizeof(ctypes.c_uint32),
    "long long": ctypes.sizeof(ctypes.c_longlong),
    "unsigned long long": ctypes.sizeof(ctypes.c_ulonglong),
    "int64_t": ctypes.sizeof(ctypes.c_int64),
}

#: Spellings whose size depends on the data model, or that are not integer
#: types at all: never compared, so they can never manufacture a break.
_UNKNOWN = ("long", "unsigned long", "wchar_t", "?", "", "MyTypedef")


def _snap(version: str, underlying: str) -> AbiSnapshot:
    enum = EnumType(name="E", members=[EnumMember("A", 0)], underlying_type=underlying)
    func = Function(
        name="f", mangled="f", return_type="void", params=[Param(name="e", type="E")]
    )
    return AbiSnapshot(
        library="libe.so",
        version=version,
        from_headers=True,
        functions=[func],
        enums=[enum],
    )


def _underlying_kinds(old: str, new: str) -> list[str]:
    result = compare(_snap("1", old), _snap("2", new))
    return [
        c.kind.value
        for c in result.changes
        if c.kind.value == "enum_underlying_size_changed"
    ]


@pytest.mark.parametrize("spelling", sorted(_ORACLE))
def test_size_table_matches_the_host_c_abi(spelling: str) -> None:
    assert underlying_byte_size(spelling) == _ORACLE[spelling]


@pytest.mark.parametrize(
    ("old", "new"), list(itertools.permutations(sorted(_ORACLE), 2))
)
def test_reported_exactly_when_the_size_differs(old: str, new: str) -> None:
    expected = 1 if _ORACLE[old] != _ORACLE[new] else 0
    assert len(_underlying_kinds(old, new)) == expected


@pytest.mark.parametrize(
    ("old", "new"), [(u, k) for u in _UNKNOWN for k in ("unsigned char", "int")]
)
def test_an_unknown_spelling_never_reports(old: str, new: str) -> None:
    assert _underlying_kinds(old, new) == []
    assert _underlying_kinds(new, old) == []


def test_qualifiers_do_not_change_the_size() -> None:
    assert underlying_byte_size("const unsigned  char") == 1
    assert _underlying_kinds("unsigned char", "const unsigned char") == []


def test_finding_carries_the_dwarf_pass_values() -> None:
    """Byte sizes, the DWARF pass's spelling, so the two collapse into one."""
    result = compare(_snap("1", "unsigned char"), _snap("2", "unsigned int"))
    (change,) = [
        c for c in result.changes if c.kind.value == "enum_underlying_size_changed"
    ]
    assert (change.symbol, change.old_value, change.new_value) == ("E", "1", "4")
    assert result.verdict.value == "BREAKING"


def _platform_snap(
    version: str, underlying: str, platform: str, pointer: int
) -> AbiSnapshot:
    from abicheck.model.elf_facts import ElfMetadata

    snap = _snap(version, underlying)
    snap.platform = platform
    if platform == "elf":
        snap.elf = ElfMetadata(pointer_size=pointer)
    return snap


@pytest.mark.parametrize(
    ("platform", "pointer", "long_size"),
    [("elf", 8, 8), ("elf", 4, 4), ("pe", 8, 4)],
)
@pytest.mark.parametrize("other", ["int", "long long"])
def test_long_is_sized_by_the_targets_data_model(
    platform: str, pointer: int, long_size: int, other: str
) -> None:
    """LP64, ILP32 and LLP64: ``long`` vs ``int``/``long long`` differs
    exactly when the data model says the widths differ."""
    other_size = {"int": 4, "long long": 8}[other]
    result = compare(
        _platform_snap("1", other, platform, pointer),
        _platform_snap("2", "long int", platform, pointer),
    )
    found = [
        c for c in result.changes if c.kind.value == "enum_underlying_size_changed"
    ]
    assert len(found) == (1 if long_size != other_size else 0)


def test_long_without_a_known_data_model_never_reports() -> None:
    assert _underlying_kinds("int", "long") == []


@pytest.mark.parametrize(
    ("cpu_type", "expected"),
    [
        ("ARM64", 8),
        ("x86_64", 8),
        ("PowerPC64", 8),
        ("i386", 4),
        ("ARM", 4),
        ("", None),
        ("0x99", None),
    ],
)
def test_macho_long_follows_the_selected_slice(
    cpu_type: str, expected: int | None
) -> None:
    """A thin 32-bit Mach-O image has a 4-byte ``long``; an unknown slice
    sizes nothing, so it can never manufacture a break."""
    from abicheck.compare.enum_underlying import long_byte_size
    from abicheck.model.macho_facts import MachoMetadata

    snap = _snap("1", "int")
    snap.platform = "macho"
    snap.macho = MachoMetadata(cpu_type=cpu_type)
    assert long_byte_size(snap) == expected


#: spelling -> whether the host C ABI's type holds negative values.
_SIGNED = {
    "signed char": True,
    "unsigned char": False,
    "short": True,
    "std::uint16_t": False,
    "int": True,
    "const unsigned int": False,
    "long": True,
    "unsigned long": False,
    "std::int64_t": True,
    "uint64_t": False,
}


def _sign_kinds(old: str, new: str, scoped: bool | None, **sides) -> list[str]:
    snaps = [_snap("1", old), _snap("2", new)]
    for snap in snaps:
        snap.elf = ElfMetadata()
        snap.declarations.enums[0].is_scoped = scoped
        snap.from_headers = sides.get("from_headers", True)
    snaps[1].declarations.enums[0].members += sides.get("added", [])
    result = compare(*snaps)
    found = [
        c.kind.value
        for c in result.changes
        if c.kind.value == "enum_underlying_signedness_changed"
    ]
    # An old binary reads a value outside the common range differently.
    if sides.get("from_headers", True):
        assert not found or result.verdict is Verdict.BREAKING
    return found


def _sign_moved(old: str, new: str) -> bool:
    sizes = {underlying_byte_size(s, ElfMetadata().pointer_size) for s in (old, new)}
    return len(sizes) == 1 and _SIGNED[old] != _SIGNED[new]


@pytest.mark.parametrize("scoped", [True, False])
@pytest.mark.parametrize(("old", "new"), list(itertools.permutations(_SIGNED, 2)))
def test_signedness_is_reported_at_an_equal_size(
    old: str, new: str, scoped: bool
) -> None:
    """Scoped or not: with the enumerators unchanged, only an explicit
    ``enum E : type`` can move the sign."""
    expected = ["enum_underlying_signedness_changed"] if _sign_moved(old, new) else []
    assert _sign_kinds(old, new, scoped) == expected


def test_a_sign_that_moved_with_the_enumerators_is_theirs() -> None:
    """``enum E { A }`` that gains ``B = -1`` turns signed on its own."""
    added = [EnumMember("B", -1)]
    assert _sign_kinds("unsigned int", "int", False, added=added) == []
    # A scoped enum's type never follows its enumerators.
    assert _sign_kinds("unsigned int", "int", True, added=added) != []


@pytest.mark.parametrize(("scoped", "reported"), [(True, 1), (False, 1), (None, 0)])
def test_without_headers_a_known_scope_vouches_for_the_type(scoped, reported) -> None:
    """DWARF records the scope only for an enum whose type it names; without
    that the type may be the ``int`` default."""
    found = _sign_kinds("int", "unsigned int", scoped, from_headers=False)
    assert len(found) == reported


def test_the_sign_of_plain_char_is_the_targets() -> None:
    sides = [_snap("1", "char"), _snap("2", "unsigned char")]
    for side in sides:
        side.declarations.enums[0].is_scoped = True
    assert not any("signedness" in c.kind.value for c in compare(*sides).changes)


@pytest.mark.parametrize("carrier", ["enum", "parameter", "field"])
@pytest.mark.parametrize("name", ["char", "short", "int"])
@pytest.mark.parametrize("flipped", [False, True], ids=["to_unsigned", "to_signed"])
def test_a_sign_change_has_one_verdict_for_every_carrier(
    carrier: str, name: str, flipped: bool
) -> None:
    """An old client that passes -1 is read wrongly in all three places.

    An 8-byte parameter or field is left out: `abi_equivalent` still calls its
    sign change compatible.
    """
    signed, unsigned = f"signed {name}", f"unsigned {name}"
    if name != "char":
        signed = name
    # The harm itself, computed by the host rather than by abicheck.
    raw = {
        "char": ctypes.c_byte,
        "short": ctypes.c_short,
        "int": ctypes.c_int,
    }[name](-1)
    size = ctypes.sizeof(raw)
    assert int.from_bytes(bytes(raw), "little") == 256**size - 1 != raw.value

    sides = []
    for version, spelling in (("1", signed), ("2", unsigned)):
        snap = _snap(version, spelling if carrier == "enum" else "int")
        snap.elf = ElfMetadata()
        snap.declarations.enums[0].is_scoped = True
        if carrier == "parameter":
            snap.declarations.functions.append(
                Function(
                    name="take",
                    mangled="take",
                    return_type="void",
                    params=[Param(name="v", type=spelling)],
                )
            )
        if carrier == "field":
            snap.declarations.types.append(
                RecordType(
                    name="Rec",
                    kind="struct",
                    size_bits=8 * size,
                    fields=[TypeField(name="v", type=spelling, offset_bits=0)],
                )
            )
            # A public function has to reach the record.
            snap.declarations.functions.append(
                Function(
                    name="read",
                    mangled="read",
                    return_type="void",
                    params=[Param(name="r", type="Rec *")],
                )
            )
        sides.append(snap)
    if flipped:
        sides.reverse()
    assert compare(*sides).verdict is Verdict.BREAKING
