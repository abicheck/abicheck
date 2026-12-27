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

"""A compatible layout conclusion that a config-level layout flag would undo (ADR-095).

At stripped ``{B,H}`` the layout comes from the public headers, parsed under
the default layout configuration. A flag the header cannot carry
(``-fpack-struct=N``, ``-fshort-enums``) changes that layout, and nothing in a
stripped binary records it. Most conclusions do not depend on it; the following do,
because they hold only *by virtue of* padding or an ``int``-sized enum:

* a field added to a record whose size did not change (it landed in tail
  padding or an interior hole: packing removes the hole, so the size or an
  offset moves);
* an enum without a fixed underlying type whose value range now needs a wider
  short-enum width (1 -> 2 -> 4 bytes) while its header size is unchanged;
* a stripped ELF load switches between a visible field offset and the
  offset under packing, in the padding before the same field.

For each, this detector emits ``LAYOUT_BUILD_CONFIG_UNVERIFIED``
(``COMPATIBLE_WITH_RISK``), so the pair cannot read as a clean ``COMPATIBLE``.
It is silent when either side carries DWARF or build-context evidence, or when
the header parse already received a layout flag: then the layout is not
merely assumed.
"""

from __future__ import annotations

from collections.abc import Mapping

from ..detector_registry import registry
from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.debug_evidence import debug_info_evidence
from ..model.entities import EnumType, RecordType
from ..model.execution_cache import memoized_property
from ..model.knowledge import flag_spellings, load_pack
from ..model.snapshot import AbiSnapshot
from .guarded_layouts import guarded_layout_changes
from .member_moves import member_moves
from .member_types import MemberTypes
from .packed_absorption import grows_when_packed
from .pointer_layout import pointer_layout_risks
from .record_layout import RecordLayoutIndex, record_layout_index
from .reserved_space import header_reserved_uses

__all__ = [
    "LAYOUT_KINDS",
    "LAYOUT_SWITCHES",
    "UNWITNESSED_LAYOUT_SWITCHES",
    "build_config_sensitive_changes",
    "layout_config_unverified",
    "short_enum_width",
]

#: The kinds a layout-affecting option produces. A flag_delta rule in the
#: knowledge pack that predicts one of them names a layout switch (ADR-098 D7).
LAYOUT_KINDS: frozenset[str] = frozenset(
    {ChangeKind.TYPE_SIZE_CHANGED.name, ChangeKind.ENUM_UNDERLYING_SIZE_CHANGED.name}
)

#: Layout switches the pack does not witness yet, listed with the reason.
#: ``-malign-double`` only changes ``double`` alignment on 32-bit x86; the
#: x86-64 witness campaign records it with no effect, so no rule can ship for
#: it until an i386 toolchain witnesses it.
UNWITNESSED_LAYOUT_SWITCHES: frozenset[str] = frozenset(
    {"-malign-double", "-mno-align-double"}
)

#: Compile switches that change record or enum layout without the header
#: saying so, by option name (``-fpack-struct=N`` is ``-fpack-struct``). A
#: header parse that received one is not assuming the default. Read from the
#: witnessed knowledge pack, plus the explicit residue above.
LAYOUT_SWITCHES: frozenset[str] = (
    flag_spellings(load_pack(), LAYOUT_KINDS) | UNWITNESSED_LAYOUT_SWITCHES
)


def _option_name(arg: str) -> str:
    """The option name of a compile argument: everything before its ``=`` value."""
    return arg.partition("=")[0]


_INT_UNDERLYING = frozenset({"int", "unsigned int", "signed int", "unsigned"})


def _side_unverified(snap: AbiSnapshot) -> bool:
    if not snap.from_headers or debug_info_evidence(snap).any:
        return False
    if snap.parsed_with_build_context:
        return False
    return not any(
        _option_name(arg) in LAYOUT_SWITCHES for arg in snap.ast_compile_args
    )


def layout_config_unverified(old: AbiSnapshot, new: AbiSnapshot) -> bool:
    """Both sides' layout is header-derived under an assumed default configuration."""
    return _side_unverified(old) and _side_unverified(new)


def short_enum_width(values: list[int]) -> int:
    """Byte width gcc/clang ``-fshort-enums`` picks for an enum holding *values*."""
    if not values:
        return 1
    lo, hi = min(values), max(values)
    for width in (1, 2, 4):
        bits = width * 8
        if (lo >= 0 and hi < (1 << bits)) or (
            lo >= -(1 << (bits - 1)) and hi < (1 << (bits - 1))
        ):
            return width
    return 8


class _KeptBytes:
    """The members of the new record that keep bytes the old one had:
    :func:`~.member_moves.member_moves` and reserved bytes put into use, over two
    snapshots whose layout indexes are built only when a record needs them."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self._sides = old, new
        self._types = MemberTypes(old, new)

    @memoized_property
    def _indexes(self) -> tuple[RecordLayoutIndex, RecordLayoutIndex]:
        before, after = (
            record_layout_index(
                side.canonical_ir,
                side.declarations.types,
                side.elf,
                side.declarations.functions,
            )
            for side in self._sides
        )
        return before, after

    def __call__(self, before: RecordType, after: RecordType) -> frozenset[str]:
        moved = member_moves(before, after, *self._indexes, self._types).new
        uses = header_reserved_uses(before, after, self._sides)
        return moved.union(*(use.filled for use in uses))


def _record_change(
    old_rec: RecordType,
    new_rec: RecordType,
    slots: Mapping[str, str],
    kept_bytes: _KeptBytes,
) -> str | None:
    if old_rec.is_opaque or new_rec.is_opaque or old_rec.kind == "union":
        return None
    if old_rec.size_bits is None or old_rec.size_bits != new_rec.size_bits:
        return None
    old_names = {f.name for f in old_rec.fields}
    # A field at an offset an old field already starts at reuses that storage
    # (a rename, or a reserved slot put to use): it is not new data absorbed
    # by padding, so packing cannot shift it.
    old_offsets = {f.offset_bits for f in old_rec.fields if f.offset_bits is not None}
    added = [
        f.name
        for f in new_rec.fields
        if f.name
        and f.name not in old_names
        and f.offset_bits not in old_offsets
        and grows_when_packed(f, old_rec, new_rec, slots)
    ]
    if added:
        moved = kept_bytes(old_rec, new_rec)
        added = [name for name in added if name not in moved]
    if not added:
        return None
    return (
        f"field(s) {', '.join(added)} added without a size change "
        f"({old_rec.size_bits // 8} bytes): absorbed by padding that packing removes"
    )


def _enum_change(old_enum: EnumType, new_enum: EnumType) -> str | None:
    if old_enum.is_scoped or new_enum.is_scoped:
        return None  # a scoped enum always has a fixed underlying type
    # The first negative enumerator can change the frontend's default
    # spelling from unsigned int to int without changing the header width.
    # Under -fshort-enums the sign bit can force a wider storage unit.
    if (
        old_enum.underlying_type not in _INT_UNDERLYING
        or new_enum.underlying_type not in _INT_UNDERLYING
    ):
        return None
    old_values = [m.value for m in old_enum.members]
    new_values = [m.value for m in new_enum.members]
    # A change of base without entering or leaving the negative range can
    # be an explicit choice of fixed type. Keep the previous exclusion.
    if old_enum.underlying_type != new_enum.underlying_type and (
        any(v < 0 for v in old_values) == any(v < 0 for v in new_values)
    ):
        return None
    old_w = short_enum_width(old_values)
    new_w = short_enum_width(new_values)
    if old_w == new_w:
        return None
    return (
        f"value range needs {new_w} bytes (was {old_w}) under -fshort-enums "
        f"while the header-derived size is unchanged"
    )


def build_config_sensitive_changes(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    if not layout_config_unverified(old, new):
        return []
    changes = pointer_layout_risks(old, new)
    kept_bytes = _KeptBytes(old, new)
    old_recs = {r.qualified_name or r.name: r for r in old.declarations.types}
    for new_rec in new.declarations.types:
        key = new_rec.qualified_name or new_rec.name
        old_rec = old_recs.get(key)
        if old_rec is None:
            continue
        slots = old.resolved_slot_types or {}
        why = _record_change(old_rec, new_rec, slots, kept_bytes)
        if why:
            changes.append(
                make_change(
                    ChangeKind.LAYOUT_BUILD_CONFIG_UNVERIFIED,
                    symbol=new_rec.name,
                    name=new_rec.name,
                    new=why,
                    qualified_name=key,
                    entity_id=old_rec.entity_id or new_rec.entity_id,
                )
            )
    old_enums = {e.qualified_name or e.name: e for e in old.declarations.enums}
    for new_enum in new.declarations.enums:
        key = new_enum.qualified_name or new_enum.name
        old_enum = old_enums.get(key)
        if old_enum is None:
            continue
        why = _enum_change(old_enum, new_enum)
        if why:
            changes.append(
                make_change(
                    ChangeKind.LAYOUT_BUILD_CONFIG_UNVERIFIED,
                    symbol=new_enum.name,
                    name=new_enum.name,
                    new=why,
                    qualified_name=key,
                    entity_id=old_enum.entity_id or new_enum.entity_id,
                )
            )
    return changes


@registry.detector("layout_build_config")
def _diff_layout_build_config(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    return [
        *build_config_sensitive_changes(old, new),
        *guarded_layout_changes(old, new),
    ]
