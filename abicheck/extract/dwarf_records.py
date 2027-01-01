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

"""Small, dependency-free DWARF record-type helpers, shared out of
``dwarf_snapshot.py`` (ADR-061: ``dwarf_snapshot.py`` is a legacy root
module still migrating its responsibilities into ``extract/`` piece by
piece; these four free functions have no dependency on the builder's own
state, so they move first).

Leaf module: depends only on ``dwarf_utils`` and ``model`` (allowed:
``extract -> model``, ADR-061) -- nothing above.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..dwarf_utils import (
    attr_bool as _attr_bool,
    attr_int as _attr_int,
    attr_str as _attr_str,
    decode_member_location as _decode_member_location,
    resolve_die_ref as _resolve_die_ref,
    resolve_type_die as _resolve_type_die,
    unit_producer,
)
from ..model import Visibility
from ..model.fact import Fact
from .dwarf_member_pointer import qualify_member_pointer

__all__ = [
    "backfill_variable_alignment",
    "bitfield_offset_bits",
    "bitfield_type_name",
    "format_qualified_type_name",
    "gcc_unsigned_bitfields",
    "local_vptr_member_offset_bits",
    "record_kind_from_tag",
    "variable_is_const",
]

_DECLARATOR_TAGS = (
    "DW_TAG_pointer_type",
    "DW_TAG_reference_type",
    "DW_TAG_rvalue_reference_type",
)


def format_qualified_type_name(
    die: Any,
    CU: Any,
    resolve_inner: Callable[[Any], tuple[str, int] | None],
) -> tuple[str, int]:
    """Render a ``DW_TAG_const_type``/``DW_TAG_volatile_type``/
    ``DW_TAG_restrict_type`` node (*die*) as ``(name, byte_size)``, placing
    *qualifier* on the correct side of *inner_info*'s own name.

    DWARF's qualifier nodes carry no positional information of their own --
    the caller (``dwarf_snapshot._compute_type_name``) must decide where to
    print the qualifier purely from what *die*'s own immediate
    ``DW_AT_type`` points at. C++'s declarator grammar spells a qualifier
    on a pointer/reference itself AFTER the sigil (``int* const``, a const
    pointer) but a qualifier on anything else BEFORE it (``const int``) --
    so ``int* const`` (qualifier wraps a ``DW_TAG_pointer_type`` directly)
    and ``const int*`` (qualifier wraps only the pointee, sitting one level
    deeper) must render as different text. Without this distinction both
    collapse to the identical ``"const int *"`` (Codex review, PR #1021,
    fresh evidence), silently losing the const-pointer-vs-pointer-to-const
    distinction from the reconstructed spelling -- only the separate,
    structural ``Variable.is_const``/``cv_qualification`` fields (see
    :func:`variable_is_const`) still carry it correctly.
    """
    qualifier = die.tag.split("_")[2].lower()
    inner = resolve_inner(die)
    if inner is None:
        return qualifier, 0
    name, size = inner

    def resolve_name(child: Any) -> str | None:
        info = resolve_inner(child)
        return info[0] if info is not None else None

    if member := qualify_member_pointer(die, CU, name, resolve_name):
        return (member, size)
    if _qualifier_wraps_declarator(die, CU):
        return (f"{name} {qualifier}", size)
    return (f"{qualifier} {name}", size)


def _qualifier_wraps_declarator(die: Any, CU: Any) -> bool:
    """Whether *die*'s own immediate ``DW_AT_type`` is a pointer/reference
    type -- see :func:`format_qualified_type_name`'s own docstring."""
    if "DW_AT_type" not in die.attributes:
        return False
    try:
        inner_die = _resolve_die_ref(die, "DW_AT_type", CU)
    except Exception:  # noqa: BLE001
        return False
    return inner_die is not None and inner_die.tag in _DECLARATOR_TAGS


def record_kind_from_tag(tag: str) -> str:
    """Return the ABI kind string for a record-type DWARF tag.

    Maps ``DW_TAG_union_type`` → ``"union"``, ``DW_TAG_class_type`` →
    ``"class"``, and everything else (``DW_TAG_structure_type``) → ``"struct"``.
    """
    if tag == "DW_TAG_union_type":
        return "union"
    if tag == "DW_TAG_class_type":
        return "class"
    return "struct"


def local_vptr_member_offset_bits(child: Any) -> int | None:
    """Bit offset of *child* if it is the compiler's artificial vptr member.

    GCC names it ``_vptr.<Class>``, Clang ``_vptr$<Class>`` — both emit it as
    an ``DW_TAG_member`` with ``DW_AT_artificial: true`` and a real
    ``DW_AT_data_member_location`` (verified against real GCC 13/Clang 18
    ``-g`` output). Returns ``None`` for any other member, including a
    non-artificial member and an artificial member that isn't the vptr (e.g.
    a compiler-synthesized default argument holder) — the ``_vptr`` name
    prefix is the identifying signal, not artificiality alone.
    """
    if child.tag != "DW_TAG_member" or not _attr_bool(child, "DW_AT_artificial"):
        return None
    member_name = _attr_str(child, "DW_AT_name") or ""
    if not member_name.startswith("_vptr"):
        return None
    loc = child.attributes.get("DW_AT_data_member_location")
    byte_offset = _decode_member_location(loc.value if loc is not None else None)
    return None if byte_offset is None else byte_offset * 8


_TRANSPARENT_QUALIFIER_TAGS = ("DW_TAG_volatile_type", "DW_TAG_restrict_type")


def variable_is_const(type_die: Any, CU: Any) -> bool:
    """Whether a variable's own OUTERMOST declared type is const-qualified,
    walking the LEADING run of pure cv-qualifier wrapper DIEs
    (``DW_TAG_const_type``/``DW_TAG_volatile_type``/``DW_TAG_restrict_type``)
    rather than checking only the immediate one.

    ``const volatile int cv`` and ``volatile const int cv`` are the
    identical type in C++ (qualifier order in source is not semantically
    meaningful), but GCC does not always encode them with the type the
    variable's ``DW_AT_type`` points to being ``DW_TAG_const_type``
    itself -- confirmed with a real compiled fixture: ``const volatile
    int`` nests ``DW_TAG_volatile_type`` (outer) around
    ``DW_TAG_const_type`` (inner), so checking only the immediate type
    die's own tag (this function's own previous, inline form in
    ``dwarf_snapshot.py``) silently reported ``is_const=False`` for a
    genuinely const-qualified variable (Codex review, PR #1021, fresh
    evidence). ``DW_TAG_restrict_type`` is transparent to this walk for the
    identical reason (Codex review, PR #1021, second round, fresh
    evidence): a real ``int * const restrict`` global nests
    ``DW_TAG_restrict_type`` outside ``DW_TAG_const_type``, so a walk that
    stopped at any qualifier tag it didn't specifically recognize as
    "keep going" silently lost the known ``const`` behind a `restrict`
    wrapper the same way the first round lost it behind `volatile`.
    Bounded to 10 wrapper levels -- the same defensive limit
    ``dwarf_declaration_signatures.pointer_depth`` already
    uses for an analogous DIE-chain walk -- so a malformed or (in
    principle) cyclic DWARF chain can't loop forever; no real C++
    declaration nests cv-qualifiers anywhere near that deep.
    """
    depth = 0
    while type_die is not None and depth < 10:
        if type_die.tag == "DW_TAG_const_type":
            return True
        if type_die.tag not in _TRANSPARENT_QUALIFIER_TAGS:
            return False
        type_die = _resolve_type_die(type_die, CU)
        depth += 1
    return False


def admit_subprogram(
    *,
    is_deleted: bool,
    is_exported: bool,
    is_external: bool,
    is_pure_virtual: bool = False,
) -> Visibility | None:
    """The surface-admission rule for a defined ``DW_TAG_subprogram``:
    its :class:`Visibility`, or ``None`` when the DIE must be dropped.

    A subprogram must be in the ELF dynamic export set -- except a deleted
    one, which is kept for cross-reference precisely because it has no symbol
    in the new binary, and a member pure virtual's declaration, which has no
    definition and so no symbol, yet is part of its class's interface (its
    vtable slot). An external-linkage definition (``DW_AT_external``,
    i.e. not a C ``static``) that is absent from the set had its ELF
    visibility hidden: recorded rather than dropped, so it stays
    distinguishable from an outright removal (``catalog/cases/
    case06_visibility``). One with no external linkage at all was never part
    of the ABI and is dropped.

    Note what this deliberately does *not* answer: whether the artifact
    exports the subprogram. A deleted one returns ``PUBLIC`` while having no
    symbol at all, so the caller passes its own *is_exported* to the export
    surface fact rather than re-deriving it from this return value -- see
    ``extract.surface_fact_producers.debug_info_surface_facts``.
    """
    if is_deleted or is_exported or is_pure_virtual:
        return Visibility.PUBLIC
    return Visibility.HIDDEN if is_external else None


def backfill_variable_alignment(variables: list[Any], mangled: str, die: Any) -> None:
    """Carry a later DIE's ``DW_AT_alignment`` onto the already-recorded
    variable *mangled* when that one recorded none.

    A unit that only references ``extern int g;`` is often walked before the
    unit defining ``_Alignas(16) int g``; the first DIE wins the de-duplication,
    so without this the declared alignment would be lost. Only a DIE that
    carries the attribute triggers the lookup, so the common duplicate costs
    nothing. The stronger of two declared alignments wins (an ``extern``
    declaration's ``aligned(8)`` against the definition's ``aligned(16)``):
    the object is placed at the definition's, which consumers may rely on.
    """
    align = _attr_int(die, "DW_AT_alignment")
    if align <= 0:
        return
    for var in variables:
        if var.mangled == mangled:
            if var.alignment_bits is None or var.alignment_bits < align * 8:
                var.alignment_bits = align * 8
                var.alignment_bits_fact = Fact.present(align * 8)
            return


def gcc_unsigned_bitfields(producer: str) -> bool:
    """Recognize either GCC C spelling, respecting the last signedness option."""
    if not producer.startswith("GNU C") or producer.startswith("GNU C++"):
        return False
    for option in reversed(producer.split()):
        if option in ("-funsigned-bitfields", "-fno-signed-bitfields"):
            return True
        if option in ("-fsigned-bitfields", "-fno-unsigned-bitfields"):
            return False
    return False


def bitfield_type_name(die: Any, cu: Any, name: str) -> str:
    """Recover the unsigned int carrier GCC 13 calls __unknown__.

    Only the direct base of a named field in this C compilation unit is
    eligible. A typedef named __unknown__ or a base shared by other kinds
    of slots must keep its own spelling. DW_ATE_unsigned is 0x07.
    """
    if name != "__unknown__" or not 1 <= _attr_int(die, "DW_AT_bit_size") <= 32:
        return name
    base = _resolve_type_die(die, cu)
    if (
        base is None
        or base.tag != "DW_TAG_base_type"
        or _attr_int(base, "DW_AT_encoding") != 7
        or _attr_int(base, "DW_AT_byte_size") != 4
        or _attr_int(base, "DW_AT_bit_size") not in (0, 32)
    ):
        return name
    config = cu.dwarfinfo.config
    if config.machine_arch != "x64" or config.default_address_size != 8:
        return name
    if gcc_unsigned_bitfields(unit_producer(cu.get_top_DIE())):
        return "unsigned int"
    return name


def legacy_bitfield_unit_override(
    die: Any, bit_size: int, field_byte_size: int | None
) -> int | None:
    """Storage size when a legacy bit-field overrides its referenced type."""
    if (
        bit_size
        and "DW_AT_bit_offset" in die.attributes
        and "DW_AT_data_bit_offset" not in die.attributes
    ):
        explicit = _attr_int(die, "DW_AT_byte_size")
        if explicit > 0 and explicit != field_byte_size:
            return explicit
    return None


def bitfield_offset_bits(
    die: Any, cu: Any, byte_offset: int | None, type_bytes: int | None, width: int
) -> int | None:
    """Bit position from the enclosing record's start, in target address order."""
    if "DW_AT_data_bit_offset" in die.attributes:
        return _attr_int(die, "DW_AT_data_bit_offset")
    if byte_offset is None:
        return None
    if "DW_AT_bit_offset" not in die.attributes:
        return byte_offset * 8
    # DWARF v2-4 bit_offset counts from the high end of the storage unit.
    high_offset = _attr_int(die, "DW_AT_bit_offset")
    if cu.structs.little_endian:
        unit_bytes = _attr_int(die, "DW_AT_byte_size") or type_bytes
        if not unit_bytes:
            return None
        high_offset = unit_bytes * 8 - high_offset - width
    return byte_offset * 8 + high_offset


def is_static_data_member(die: Any) -> bool:
    """Whether a ``DW_TAG_member`` is a static data member.

    Before DWARF 5 (which uses ``DW_TAG_variable``) a producer writes one as a
    member marked as a declaration; it takes no space in the object.
    """
    return _attr_bool(die, "DW_AT_declaration") or _attr_bool(die, "DW_AT_external")


def member_byte_offset(die: Any) -> int | None:
    """The byte a ``DW_TAG_member`` starts at; ``None`` when it is unevaluable."""
    location = die.attributes.get("DW_AT_data_member_location")
    return 0 if location is None else _decode_member_location(location.value)


def value_cv(die: Any, CU: Any) -> tuple[bool, bool]:
    """``(const, volatile)`` of the object *die* declares.

    Producers nest the qualifier DIEs in either order, and a typedef may hold
    one, so every layer above the unqualified type is read. An array takes its
    element's qualifiers.
    """
    seen: set[str] = set()
    for _ in range(16):
        die = _resolve_type_die(die, CU)
        if die is None or die.tag not in _CV_TRANSPARENT:
            break
        seen.add(die.tag)
    return "DW_TAG_const_type" in seen, "DW_TAG_volatile_type" in seen


_CV_TRANSPARENT = frozenset(
    {
        "DW_TAG_const_type",
        "DW_TAG_volatile_type",
        "DW_TAG_restrict_type",
        "DW_TAG_atomic_type",
        "DW_TAG_typedef",
        "DW_TAG_array_type",
    }
)
