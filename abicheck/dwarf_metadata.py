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

"""DWARF-aware type layout extraction via pyelftools.

Reads DWARF debug info from a compiled .so to extract:
- Struct/class/union sizes and field layouts (offsets, types)
- Enum underlying types and member values
- Alignment information

Requires binaries compiled with -g (DWARF debug info).
If DWARF is absent, returns empty DwarfMetadata gracefully.

See docs/adr/001-technology-stack.md — Sprint 3 layer.

## Design notes

### Iterative traversal
_walk_die_iter uses an explicit collections.deque to avoid Python's
recursion limit (default 1000). Real C++ DWARF trees with deep namespaces
and template specializations can exceed 200 DIE levels of nesting.

### CU-relative vs absolute DWARF references
In DWARF 4, DW_AT_type uses CU-relative offsets (DW_FORM_ref1/2/4/8/udata).
pyelftools' CompileUnit.cu_offset is the absolute position of the CU header
in .debug_info. _resolve_ref() handles both forms transparently.

### Type-resolution caching
_die_to_type_info results are memoized per parse call using a dict keyed by
(cu_offset, die_offset). This avoids the O(n×m) re-resolution overhead when
the same base type DIE (e.g. `int`) appears in hundreds of struct members.

### Bit-field positions
DW_AT_data_bit_offset gives a position from the enclosing record's start.
For legacy DW_AT_bit_offset the producer counts from the high end of the
storage unit. Convert using the target byte order and the field width.
"""

# pylint: disable=invalid-name  # CU is the standard DWARF term (Compilation Unit)
from __future__ import annotations

import collections
import logging
import os
import stat
from dataclasses import replace
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from .dwarf_utils import (
    BASE_PRUNE_TAGS,
    _strided,
    array_type_info,
    attr_bool as _attr_bool,  # noqa: F401
    attr_constant,
    attr_int as _attr_int,
    attr_str as _attr_str,
    base_type_name as _base_type_name,
    decode_member_location as _decode_member_location,
    has_real_dwarf_info,
    has_unevaluable_bound,
    resolve_die_ref as _resolve_ref,
)
from .extract import (
    debug_section_presence as _sections,
    dwarf_member_pointer as _member_pointer,
)
from .extract.dwarf_abi_fact import dwarf_type_abi_fact

# Fact dataclasses live in the model package (ADR-061 Phase 5): this module
# parses into them and re-exports them so the historical
# ``from abicheck.dwarf_metadata import DwarfMetadata`` spelling keeps resolving.
from .extract.dwarf_address_size import address_type_size
from .extract.dwarf_definition_view import definition_view
from .extract.dwarf_records import (
    bitfield_offset_bits,
    is_static_data_member,
    legacy_bitfield_unit_override,
)
from .extract.dwarf_subtree_index import open_indexed_dwarf_info
from .extract.dwarf_template_names import declared_name
from .extract.dwarf_variable_alignment import record_alignment
from .extract.parse_failures import note_debug_info_read_failure
from .model.abi_fundamental import AbiFundamental
from .model.atomic_spelling import atomic_spelling
from .model.availability import FactStatus
from .model.dwarf_facts import (
    DwarfMetadata as DwarfMetadata,
    EnumInfo as EnumInfo,
    FieldInfo as FieldInfo,
    StructLayout as StructLayout,
)
from .model.fact import Fact

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


# Tags whose subtrees we never descend into (function-local types, inline
# frames, lexical blocks). Registering function-local structs as ABI
# surfaces would produce noise and false positives.

# Deduplicate unknown DWARF-tag warnings per process to avoid log flooding
_SEEN_UNKNOWN_DWARF_TAGS: set[str] = set()

_SKIP_TAGS: frozenset[str] = BASE_PRUNE_TAGS | frozenset(
    {
        "DW_TAG_subprogram",
    }
)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def parse_dwarf_metadata(so_path: Path) -> DwarfMetadata:
    """Extract DWARF type layout metadata from *so_path*.

    Returns empty DwarfMetadata (has_dwarf=False) if the binary has no
    debug info or cannot be parsed. Never raises.
    """
    try:
        with open(so_path, "rb") as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode):
                log.warning("parse_dwarf_metadata: not a regular file: %s", so_path)
                return DwarfMetadata()
            return _parse(f, so_path)
    except Exception as exc:  # noqa: BLE001 - "never raises" includes MemoryError
        log.warning("parse_dwarf_metadata: failed to open/parse %s: %s", so_path, exc)
        return DwarfMetadata()


# ---------------------------------------------------------------------------
# Internal implementation
# ---------------------------------------------------------------------------


def _parse(f: Any, so_path: Path) -> DwarfMetadata:
    meta = DwarfMetadata(odr_conflicts_observed=True)
    elf = ELFFile(f)  # type: ignore[no-untyped-call]

    if not has_real_dwarf_info(elf):
        log.debug("parse_dwarf_metadata: no DWARF info in %s", so_path)
        _sections.note_orphaned_debug_sections(elf)
        return meta

    meta.has_dwarf = True
    try:  # past detection, a failure is recorded, never read as "no DWARF"
        dwarf = open_indexed_dwarf_info(elf)
        type_cache: dict[tuple[int, int], tuple[str, int | None]] = {}  # per parse
        for CU in dwarf.iter_CUs():  # type: ignore[no-untyped-call]
            _sections.note_unit_past_section(CU, dwarf)
            try:
                _process_cu(CU, meta, type_cache)
            except Exception as exc:  # noqa: BLE001
                log.warning("parse_dwarf_metadata: skipping CU in %s: %s", so_path, exc)
                note_debug_info_read_failure(
                    f"CU at {CU.cu_offset} unreadable: {exc!r}"
                )
    except Exception as exc:  # noqa: BLE001 - includes a MemoryError from a bad size
        log.warning("parse_dwarf_metadata: DWARF unreadable in %s: %s", so_path, exc)
        note_debug_info_read_failure(f"DWARF unreadable: {exc!r}")
    return meta


def _process_cu(
    CU: Any,
    meta: DwarfMetadata,
    type_cache: dict[tuple[int, int], tuple[str, int | None]],
) -> None:
    """Walk all DIEs in one Compilation Unit (iterative, no recursion)."""
    top_die = CU.get_top_DIE()
    _walk_die_iter(top_die, meta, CU, type_cache)
    _sections.note_unread_unit_rest(CU)


def _walk_die_iter(
    root_die: Any,
    meta: DwarfMetadata,
    CU: Any,
    type_cache: dict[tuple[int, int], tuple[str, int | None]],
) -> None:
    """Iterative depth-first DIE traversal with scope-qualified names.

    Carries a scope prefix (e.g. "MyNS::MyClass") through the stack so that
    identically-named types in different namespaces/classes do not collide in
    meta.structs / meta.enums.

    Uses an explicit stack to avoid Python's default recursion limit (1000),
    which can be exceeded by deeply-nested C++ template/namespace DIE trees.
    Skips subtrees rooted at function-local tags (_SKIP_TAGS).
    """
    # Stack items: (die, scope_prefix)
    stack: collections.deque[tuple[Any, str]] = collections.deque([(root_die, "")])

    while stack:
        die, scope = stack.pop()
        tag = die.tag

        if tag in _SKIP_TAGS:
            continue  # don't descend into function bodies or inlined frames

        # Determine whether this DIE contributes a scope component
        # (namespaces and named classes extend the scope prefix)
        die_name = _attr_str(die, "DW_AT_name")
        next_scope = scope

        if tag == "DW_TAG_namespace" and die_name:
            next_scope = f"{scope}::{die_name}" if scope else die_name
        elif tag in ("DW_TAG_structure_type", "DW_TAG_class_type", "DW_TAG_union_type"):
            die, scope, _ = definition_view(die, CU, scope, ())
            die_name = declared_name(die)
            qualified = f"{scope}::{die_name}" if (scope and die_name) else die_name
            _process_struct(die, meta, CU, type_cache, scope_prefix=scope)
            if die_name:
                next_scope = qualified  # nested types use this as their scope
        elif tag == "DW_TAG_enumeration_type":
            die, scope, _ = definition_view(die, CU, scope, ())
            _process_enum(die, meta, scope_prefix=scope)
        elif tag == "DW_TAG_typedef":
            _process_typedef(die, meta, CU, type_cache)
        elif tag == "DW_TAG_base_type" and die_name:
            bsize = _attr_int(die, "DW_AT_byte_size")
            if bsize:
                # Same-name base types must agree on size within a binary; keep
                # the first non-zero size seen (a later 0 is a declaration).
                meta.base_types.setdefault(die_name, bsize)

        # Push children in reverse order so left-to-right DFS order is preserved
        for child in reversed(list(die.iter_children())):
            stack.append((child, next_scope))


def _process_typedef(
    die: Any,
    meta: DwarfMetadata,
    CU: Any,
    type_cache: dict[tuple[int, int], tuple[str, int | None]],
) -> None:
    """If a typedef points to an anonymous struct/enum, register it under the typedef name."""
    typedef_name = _attr_str(die, "DW_AT_name")
    if not typedef_name:
        return
    if "DW_AT_type" not in die.attributes:
        return
    try:
        target = _resolve_ref(die, "DW_AT_type", CU)
    except Exception:  # noqa: BLE001
        return

    tag = target.tag
    target_name = _attr_str(target, "DW_AT_name")

    if tag in ("DW_TAG_structure_type", "DW_TAG_class_type", "DW_TAG_union_type"):
        if not target_name and typedef_name not in meta.structs:
            _process_struct_named(
                target, meta, CU, type_cache, override_name=typedef_name
            )
    elif tag == "DW_TAG_enumeration_type":
        if not target_name and typedef_name not in meta.enums:
            _process_enum_named(target, meta, override_name=typedef_name)


# ---------------------------------------------------------------------------
# Struct / class / union
# ---------------------------------------------------------------------------


def _process_struct(
    die: Any,
    meta: DwarfMetadata,
    CU: Any,
    type_cache: dict[tuple[int, int], tuple[str, int | None]],
    scope_prefix: str = "",
) -> None:
    name = _attr_str(die, "DW_AT_name")
    if not name:
        return  # anonymous — handled via typedef in _process_typedef
    qualified = f"{scope_prefix}::{name}" if scope_prefix else name
    _process_struct_named(die, meta, CU, type_cache, override_name=qualified)


def _process_struct_named(
    die: Any,
    meta: DwarfMetadata,
    CU: Any,
    type_cache: dict[tuple[int, int], tuple[str, int | None]],
    override_name: str | None,
) -> None:
    name = override_name or _attr_str(die, "DW_AT_name")
    if not name:
        return

    byte_size = _attr_int(die, "DW_AT_byte_size")
    if byte_size == 0:
        return  # declaration-only (DW_AT_declaration) — no layout info

    is_union = die.tag == "DW_TAG_union_type"
    layout = StructLayout(
        name=name,
        byte_size=byte_size,
        alignment=record_alignment(die),
        is_union=is_union,
    )

    for child in die.iter_children():
        if child.tag != "DW_TAG_member" or is_static_data_member(child):
            continue
        child_name = _attr_str(child, "DW_AT_name")
        if not child_name:
            # Anonymous member — may be an anonymous struct/union; inline its fields
            anon_offset: int | None = 0
            if "DW_AT_data_member_location" in child.attributes:
                anon_offset = _decode_member_location(
                    child.attributes["DW_AT_data_member_location"].value
                )
            expanded = _expand_anonymous_member(child, CU, type_cache, anon_offset)
            if expanded.status is not FactStatus.PRESENT:
                # The member's fields are unknown, so the layout is: record no
                # layout for this name rather than one missing those fields
                # (which the layout diff would report as removed fields).
                log.debug(
                    "DWARF layout of %s not recorded: %s",
                    name,
                    "; ".join(expanded.diagnostics),
                )
                return
            layout.fields.extend(expanded.value or [])
        else:
            try:
                fi = _process_member(child, CU, type_cache)
            except _UnevaluableMemberLocation as exc:
                # Same rule as an unknown anonymous member: no layout for this
                # name rather than one that is missing the field.
                log.debug("DWARF layout of %s not recorded: %s", name, exc)
                return
            if fi is not None:
                layout.fields.append(fi)

    # ODR: keep the first complete definition; record a layout-distinct later
    # one as a conflict (the debug-type join reports the name ambiguous).
    if name in meta.structs:
        existing = meta.structs[name]
        if existing.byte_size != layout.byte_size:
            log.debug(
                "ODR size mismatch for %s: %d vs %d bytes (keeping first)",
                name,
                existing.byte_size,
                layout.byte_size,
            )
        _record_odr_conflict(meta.struct_odr_conflicts, existing, layout)
    else:
        meta.structs[name] = layout


def _record_odr_conflict(
    conflicts: dict[str, list[Any]], first: Any, candidate: Any
) -> None:
    """Keep *candidate* under its name when it differs from *first* and from
    every conflict already recorded -- an identical repeat (the same header
    included by two CUs) is one type, not a conflict."""
    if candidate == first:
        return
    seen = conflicts.setdefault(candidate.name, [])
    if candidate not in seen:
        seen.append(candidate)


def _expand_anonymous_member(
    die: Any,
    CU: Any,
    type_cache: dict[tuple[int, int], tuple[str, int | None]],
    byte_offset: int | None,
) -> Fact[list[FieldInfo]]:
    """Inline the fields of an anonymous struct/union member.

    DWARF uses unnamed DW_TAG_member to embed anonymous aggregates.
    Rather than discarding them, we inline their nested members so that
    layout changes inside anonymous structs/unions are still detected.

    ``FAILED`` when the member's type cannot be read (no ``DW_AT_type``, or a
    reference that does not resolve): its fields are unknown, not absent.
    ``PRESENT([])`` for an unnamed member that is not an aggregate (it
    contributes no named field). ``FAILED`` as well when its location is
    unevaluable, since every inlined offset depends on it.
    """
    if byte_offset is None:
        return Fact.failed("unnamed member location is unevaluable")
    if "DW_AT_type" not in die.attributes:
        return Fact.failed("unnamed member has no DW_AT_type")
    try:
        target = _resolve_ref(die, "DW_AT_type", CU)
    except Exception as exc:  # noqa: BLE001
        return Fact.failed(f"unnamed member type unresolved: {type(exc).__name__}")
    if target.tag not in (
        "DW_TAG_structure_type",
        "DW_TAG_class_type",
        "DW_TAG_union_type",
    ):
        return Fact.present([])

    fields: list[FieldInfo] = []
    for child in target.iter_children():
        if child.tag != "DW_TAG_member" or is_static_data_member(child):
            continue
        try:
            fi = _process_member(child, CU, type_cache)
        except _UnevaluableMemberLocation as exc:
            return Fact.failed(f"inner member location is unevaluable: {exc}")
        if fi is None:
            continue
        # An inner offset the producer could not evaluate is unknown; every
        # inlined offset that depends on it is then unknown too, so the
        # container is FAILED rather than fabricating a sum.
        if fi.byte_offset is None:
            return Fact.failed("inner member offset is unknown")
        # Adjust offset: anonymous member byte_offset + inner field offset
        fields.append(replace(fi, byte_offset=byte_offset + fi.byte_offset))
    return Fact.present(fields)


def _member_abi_fundamental(die: Any, CU: Any) -> AbiFundamental | None:
    """The member's ABI fundamental (schema v69), or ``None`` when DWARF states none."""
    fact = dwarf_type_abi_fact(die, CU)
    return None if fact is None else fact.value


class _UnevaluableMemberLocation(Exception):
    """A named member's DW_AT_data_member_location has no exact offset."""


def _process_member(
    die: Any,
    CU: Any,
    type_cache: dict[tuple[int, int], tuple[str, int | None]],
) -> FieldInfo | None:
    name = _attr_str(die, "DW_AT_name")
    if not name:
        return None  # padding — anonymous aggregates handled by caller

    # Byte offset — DW_AT_data_member_location can be a simple int or a DW_OP block
    byte_offset = 0
    if "DW_AT_data_member_location" in die.attributes:
        decoded = _decode_member_location(
            die.attributes["DW_AT_data_member_location"].value
        )
        if decoded is None:
            raise _UnevaluableMemberLocation(name)
        byte_offset = decoded

    type_name, field_byte_size = _resolve_type(die, CU, type_cache)
    bit_size = _attr_int(die, "DW_AT_bit_size")
    bit_offset = 0
    if bit_size:
        position = bitfield_offset_bits(die, CU, byte_offset, field_byte_size, bit_size)
        if position is None:
            raise _UnevaluableMemberLocation(name)
        bit_offset = position - byte_offset * 8

    return FieldInfo(
        name=name,
        type_name=type_name,
        byte_offset=byte_offset,
        byte_size=field_byte_size,
        legacy_unit_bytes=legacy_bitfield_unit_override(die, bit_size, field_byte_size),
        bit_offset=bit_offset,
        bit_size=bit_size,
        # Schema v69: the same member-DIE fact the binary-only dump's TypeField
        # reads (dwarf_snapshot.py), so the layout the depth projection rebuilds
        # from carries it too.
        type_abi_fact=_member_abi_fundamental(die, CU),
        qualified_type_name=_member_pointer.scoped_template_member_type(
            die, CU, type_name
        ),
    )


# ---------------------------------------------------------------------------
# Enum
# ---------------------------------------------------------------------------


# The members of an enum seen only as a declaration. Compared by identity: a
# definition can be empty too, and it conflicts with one that is not.
_NOT_LISTED: dict[str, int] = {}


def _process_enum(
    die: Any,
    meta: DwarfMetadata,
    scope_prefix: str = "",
) -> None:
    name = _attr_str(die, "DW_AT_name")
    if not name:
        return  # anonymous — handled via typedef in _process_typedef
    qualified = f"{scope_prefix}::{name}" if scope_prefix else name
    _process_enum_named(die, meta, override_name=qualified)


def _process_enum_named(
    die: Any,
    meta: DwarfMetadata,
    override_name: str | None,
) -> None:
    name = override_name or _attr_str(die, "DW_AT_name")
    if not name:
        return

    byte_size = _attr_int(die, "DW_AT_byte_size")
    if byte_size == 0:
        return
    declared = "DW_AT_declaration" in die.attributes
    if declared and name in meta.enums:
        return  # an opaque declaration adds nothing to what is known

    enum = EnumInfo(name, byte_size, _NOT_LISTED if declared else {})

    for child in die.iter_children():
        if child.tag == "DW_TAG_enumerator":
            member_name = _attr_str(child, "DW_AT_name")
            # DW_AT_const_value may be signed (DW_FORM_sdata → negative values)
            member_val = _attr_int(child, "DW_AT_const_value")
            if member_name:
                enum.members[member_name] = member_val

    if name not in meta.enums or meta.enums[name].members is _NOT_LISTED:
        meta.enums[name] = enum
    else:
        _record_odr_conflict(meta.enum_odr_conflicts, meta.enums[name], enum)


# ---------------------------------------------------------------------------
# DWARF reference resolution
# ---------------------------------------------------------------------------

# _resolve_ref is imported from dwarf_utils at the top of this module.


# ---------------------------------------------------------------------------
# Type resolution helpers (with memoisation)
# ---------------------------------------------------------------------------


def _attr_size(die: Any) -> int | None:
    """``DW_AT_byte_size`` of *die* as a constant, or ``None`` when it is absent
    or not written in a constant form (an expression, a reference).

    Unknown is never zero: a real zero (a flexible array member, an empty
    aggregate) is a constant 0. The shared ``attr_int`` helper returns 0 for
    absent and for non-constant values alike, so type sizes read through this.
    """
    return attr_constant(die, "DW_AT_byte_size")


def _resolve_type(
    die: Any,
    CU: Any,
    cache: dict[tuple[int, int], tuple[str, int | None]],
) -> tuple[str, int | None]:
    """Return (type_name, byte_size) for the type referenced by *die*.

    ``byte_size`` is ``None`` when the member's type size is not evaluable.
    """
    if "DW_AT_type" not in die.attributes:
        return ("unknown", None)
    try:
        type_die = _resolve_ref(die, "DW_AT_type", CU)
        return _die_to_type_info(type_die, CU, depth=0, cache=cache)
    except Exception:  # noqa: BLE001
        return ("unknown", None)


def _die_to_type_info(  # noqa: PLR0911
    die: Any,
    CU: Any,
    depth: int,
    cache: dict[tuple[int, int], tuple[str, int | None]],
) -> tuple[str, int | None]:
    """Recursively resolve a type DIE to (name, byte_size).

    Memoised by (CU.cu_offset, die.offset) so each unique type is resolved
    at most once per parse call, avoiding O(n*m) redundant traversals.
    Depth limit = 8 guards against pathological typedef chains.
    """
    if depth > 8:
        return ("...", None)

    cache_key = (CU.cu_offset, die.offset)
    if cache_key in cache:
        return cache[cache_key]

    result = _compute_type_info(die, CU, depth, cache)
    cache[cache_key] = result
    return result


def _compute_type_info(
    die: Any,
    CU: Any,
    depth: int,
    cache: dict[tuple[int, int], tuple[str, int | None]],
) -> tuple[str, int | None]:
    tag = die.tag

    if tag == "DW_TAG_base_type":
        return (
            _base_type_name(die),
            _attr_size(die),
        )

    if tag in ("DW_TAG_structure_type", "DW_TAG_class_type", "DW_TAG_union_type"):
        return _compute_record_type_info(die)

    if tag == "DW_TAG_enumeration_type":
        name = _attr_str(die, "DW_AT_name") or "<enum>"
        return (f"enum {name}", _attr_size(die))

    if tag in _member_pointer.INDIRECT_TYPE_TAGS:
        spelled = _member_pointer.indirect_type_name(
            die, CU, lambda d: _resolve_inner_type_name(d, CU, depth, cache)
        )
        return (spelled, address_type_size(die, CU))

    if tag in ("DW_TAG_reference_type", "DW_TAG_rvalue_reference_type"):
        suffix = " &&" if tag == "DW_TAG_rvalue_reference_type" else " &"
        return _compute_pointer_like_info(
            die, CU, depth, cache, suffix=suffix, fallback=f"?{suffix}"
        )

    if tag in ("DW_TAG_const_type", "DW_TAG_volatile_type", "DW_TAG_restrict_type"):
        qualifier = tag.split("_")[2].lower()
        return _compute_qualified_type_info(die, CU, depth, cache, qualifier)

    if tag == "DW_TAG_atomic_type":
        # Spelled "_Atomic" (not the generic tag.split() lowercase form) so it
        # matches the C11 keyword diff_atomic.py's _has_atomic() looks for.
        return _compute_qualified_type_info(die, CU, depth, cache, "_Atomic")

    if tag == "DW_TAG_typedef":
        return _compute_typedef_info(die, CU, depth, cache)

    if tag == "DW_TAG_array_type":
        return _compute_array_type_info(die, CU, depth, cache)

    return _compute_fallback_type_info(die, tag)


def _compute_record_type_info(die: Any) -> tuple[str, int | None]:
    name = _attr_str(die, "DW_AT_name") or "<anon>"
    # Use bare names for struct/class/union to match castxml naming.
    # Prefixes like "struct Foo" vs "Foo" can cause false type-drift reports
    # when comparing DWARF-derived layouts to castxml/header-derived models.
    return (name, _attr_size(die))


def _compute_pointer_like_info(
    die: Any,
    CU: Any,
    depth: int,
    cache: dict[tuple[int, int], tuple[str, int | None]],
    suffix: str,
    fallback: str,
) -> tuple[str, int | None]:
    pointee = _resolve_inner_type_name(die, CU, depth, cache)
    size = address_type_size(die, CU)
    if pointee is None:
        return (fallback, size)
    return (f"{pointee}{suffix}", size)


def _compute_qualified_type_info(
    die: Any,
    CU: Any,
    depth: int,
    cache: dict[tuple[int, int], tuple[str, int | None]],
    qualifier: str,
) -> tuple[str, int | None]:
    inner = _resolve_inner_type_info(die, CU, depth, cache)
    if inner is None:
        return (qualifier, None)
    inner_name, size = inner
    if member := _member_pointer.qualify_member_pointer(
        die, CU, inner_name, lambda d: _resolve_inner_type_name(d, CU, depth, cache)
    ):
        return (member, size)
    if qualifier == "_Atomic":
        return (atomic_spelling(inner_name), size)
    return (f"{qualifier} {inner_name}", size)


def _compute_typedef_info(
    die: Any,
    CU: Any,
    depth: int,
    cache: dict[tuple[int, int], tuple[str, int | None]],
) -> tuple[str, int | None]:
    name = _attr_str(die, "DW_AT_name")
    inner = _resolve_inner_type_info(die, CU, depth, cache)
    if inner is None:
        return (name or "typedef", None)
    return _member_pointer.typedef_info(die, CU, name, inner)


def _compute_array_type_info(
    die: Any,
    CU: Any,
    depth: int,
    cache: dict[tuple[int, int], tuple[str, int | None]],
) -> tuple[str, int | None]:
    inner = _resolve_inner_type_info(die, CU, depth, cache)
    # array_type_info reads an unknown element size as 0. A 0 is a real size
    # only for an unbounded or zero-length array of a known element (a
    # flexible array member); with the element unknown the array is unknown.
    element = None if inner is None else (inner[0], inner[1] or 0)
    name, size = array_type_info(die, element)
    if "DW_AT_byte_size" in die.attributes:
        return (name, attr_constant(die, "DW_AT_byte_size"))
    # A bound written as an expression or a reference is a variable length the
    # producer cannot evaluate: unknown. An absent bound is a flexible array,
    # and its 0 is real when the element size is known.
    if has_unevaluable_bound(die):
        return (name, None)
    element_unknown = inner is None or inner[1] is None
    unevaluable = element_unknown or _strided(die)
    if unevaluable or ("DW_AT_GNU_vector" in die.attributes and size == 0):
        return (name, None)
    return (name, size)


def _resolve_inner_type_info(
    die: Any,
    CU: Any,
    depth: int,
    cache: dict[tuple[int, int], tuple[str, int | None]],
) -> tuple[str, int | None] | None:
    if "DW_AT_type" not in die.attributes:
        return None
    try:
        inner_die = _resolve_ref(die, "DW_AT_type", CU)
        return _die_to_type_info(inner_die, CU, depth + 1, cache)
    except Exception:  # noqa: BLE001
        return None


def _resolve_inner_type_name(
    die: Any,
    CU: Any,
    depth: int,
    cache: dict[tuple[int, int], tuple[str, int | None]],
) -> str | None:
    inner = _resolve_inner_type_info(die, CU, depth, cache)
    return inner[0] if inner is not None else None


def _compute_fallback_type_info(die: Any, tag: str) -> tuple[str, int | None]:
    name = _attr_str(die, "DW_AT_name")
    size = _attr_size(die)
    # Log unknown DWARF type tags so gaps in type resolution are visible.
    # This helps diagnose missing coverage for new/vendor-specific DWARF extensions.
    # abi-dumper #6: __unknown__ type entries should produce a diagnostic.
    if not name:
        tag_key = tag or "<empty>"
        if tag_key not in _SEEN_UNKNOWN_DWARF_TAGS:
            _SEEN_UNKNOWN_DWARF_TAGS.add(tag_key)
            log.warning(
                "Unknown DWARF type tag: %s at offset %s",
                tag,
                getattr(die, "offset", "?"),
            )
    return (name or tag or "unknown", size)


# ---------------------------------------------------------------------------
# Attribute helpers — delegated to dwarf_utils
# ---------------------------------------------------------------------------
# _attr_str, _attr_int, and _resolve_ref are imported from dwarf_utils
# at the top of this module.

# Public alias for dwarf_unified — keeps the contract visible to mypy.
_process_cu_impl = _process_cu
