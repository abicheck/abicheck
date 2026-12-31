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

"""Backfill header-parsed record layout from DWARF (clang L2 backend support).

The clang L2 header backend (:mod:`abicheck.dumper_clang`) is a syntactic AST
dump — it never computes ``size_bits``/``alignment_bits``/field
``offset_bits``/``vtable``. When the binary being dumped also carries DWARF
debug info (the common debug-headers case), :mod:`abicheck.dumper` calls
:func:`backfill_dwarf_layout` to fill in that missing layout from the
same compiled binary's DWARF, so layout-dependent detectors are not blind
under the clang backend. Split out of ``dumper.py`` to keep that module under
the AI-readiness file-size cap.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from ..model import Function, RecordType, TypeField, replace_with_fact_sync
from ..model.abi_fundamental import FundamentalEncoding
from ..model.debug_type_match import DebugRecordFacts, match_header_records
from ..model.fact import Fact, legacy_view
from ..model.graph_join import JoinState
from .dwarf_declaration_signatures import (
    capture_dwarf_function_signatures,
    capture_dwarf_variable_signatures,
    capture_signature_typedefs,
)

if TYPE_CHECKING:
    from pathlib import Path

    from ..dwarf_metadata import DwarfMetadata
    from ..dwarf_unified import DwarfSession
    from ..elf_metadata import ElfMetadata
    from ..model.dwarf_facts import AdvancedDwarfMetadata, StructLayout, ToolchainInfo
    from ..model.semantic_ir import SemanticIR
    from .headers.manifest import ElfHeaderAstResult


def _record_from_layout(layout: StructLayout) -> RecordType:
    """A layout-only ``RecordType`` for an ODR variant, so a header record
    the matcher pairs with it is filled from that definition's own size and
    field offsets (its vtable/base facts stay not collected)."""
    return RecordType(
        name=layout.name,
        kind="union" if layout.is_union else "struct",
        size_bits=layout.byte_size * 8 if layout.byte_size else None,
        alignment_bits=layout.alignment * 8 if layout.alignment else None,
        fields=[
            TypeField(
                name=f.name,
                type=f.type_name,
                offset_bits=(
                    None
                    if f.byte_offset is None
                    else f.byte_offset * 8 + (f.bit_offset if f.bit_size else 0)
                ),
                is_bitfield=bool(f.bit_size),
                bitfield_bits=f.bit_size or None,
            )
            for f in layout.fields
        ],
        is_union=layout.is_union,
    )


def dwarf_layout_types_or_empty(
    so_path: Path,
    elf_meta: ElfMetadata,
    dwarf_meta: DwarfMetadata,
    is_clang_backend: bool,
    *,
    symbols_only: bool,
    debug_presence_only: bool,
    debug_format: str | None,
    session: DwarfSession | None,
    header_functions: Iterable[Function] = (),
) -> list[RecordType]:
    """DWARF-derived ``RecordType``\\ s of *so_path*, for ``backfill_dwarf_layout``.

    The shared DWARF session supplies callable and variable signatures for either header
    frontend. Only the layout-blind Clang backend uses the returned records.
    *is_clang_backend* must reflect the backend the header parser actually
    used, not a static guess from the requested ``--ast-frontend``: on the
    "auto" frontend, an unrecoverable castxml failure makes the parser fall
    back to clang internally, which a pre-resolved guess would miss.

    *debug_format* must also be checked directly, not inferred from
    ``dwarf_meta.has_dwarf`` alone (Codex review): when the caller forces
    ``debug_format="btf"``/``"ctf"``, ``_resolve_debug_metadata`` builds
    ``dwarf_meta`` via ``BtfMetadata.to_dwarf_metadata()``/
    ``CtfMetadata.to_dwarf_metadata()``, which sets ``has_dwarf`` to the
    BTF/CTF presence flag (for checker compatibility) rather than leaving it
    ``False`` — and no real ``DwarfSession`` is opened for that path either
    (*session* is ``None``). Passing ``session=None`` through to
    ``extract_dwarf_declarations`` would make it open *so_path* itself and
    walk whatever real ``.debug_info`` the binary happens to also carry,
    silently backfilling from the DWARF the user explicitly asked to bypass
    by forcing BTF/CTF — on a binary with both sections present, and the
    DWARF stale or otherwise not meant to be trusted, that's a real
    correctness gap, not just missed coverage.
    """
    if (
        symbols_only
        or debug_presence_only
        or debug_format in ("btf", "ctf")
        or not dwarf_meta.has_dwarf
    ):
        return []
    from ..dwarf_snapshot import extract_dwarf_declarations

    declarations = extract_dwarf_declarations(so_path, elf_meta, session=session)
    slots = declarations.resolved_slot_types
    dwarf_meta.function_signatures = capture_dwarf_function_signatures(
        declarations.functions, slots
    )
    dwarf_meta.variable_signatures = capture_dwarf_variable_signatures(
        declarations.variables, slots
    )
    _record_vtable_slots(header_functions, declarations.functions)
    dwarf_meta.signature_typedefs = capture_signature_typedefs(
        declarations.functions, declarations.variables, declarations.typedefs
    )
    return list(declarations.types) if is_clang_backend else []


def _record_vtable_slots(
    header: Iterable[Function], compiled: Iterable[Function]
) -> None:
    """Give each header virtual the slot DWARF states for it.

    No header frontend states one: a slot follows from the bases' layout.
    """
    slots = {f.mangled: f.vtable_index for f in compiled if f.is_virtual}
    for function in header:
        if function.is_virtual and function.vtable_index is None:
            function.vtable_index = slots.get(function.mangled)


@dataclass(frozen=True)
class DwarfLayoutCoherence:
    """Observability for one :func:`backfill_dwarf_layout` run (P0
    evidence-coherence audit) — *never* changes which records get
    backfilled, only records what happened, so the already-reviewed
    accept/reject decisions in :func:`backfill_dwarf_layout` stay untouched.

    ``status`` uses the same four-state vocabulary as the AST-vs-build-
    context coherence check (``compile_context_conflict``): ``"matched"``
    (every eligible record corroborated), ``"partial"`` (some corroborated,
    some had no DWARF candidate to check against at all — benign), or
    ``"mismatch"`` (at least one record's same-spelled DWARF record
    contradicted its layout — the case worth surfacing). A run with
    no DWARF types at all is not constructed by this module; the caller
    (``dumper.py``) is responsible for stamping ``AbiSnapshot
    .dwarf_layout_coherence = "unavailable"`` directly in that case, since
    :func:`backfill_dwarf_layout` returns *early* (a no-op) rather than
    running any of this bucketing logic then.
    """

    status: str
    matched: tuple[str, ...] = field(default_factory=tuple)
    mismatched: tuple[str, ...] = field(default_factory=tuple)
    unavailable_types: tuple[str, ...] = field(default_factory=tuple)
    ambiguous: tuple[str, ...] = field(default_factory=tuple)


def _coherence_status(
    *, mismatched: list[str], unavailable_types: list[str], ambiguous: list[str]
) -> str:
    if mismatched:
        return "mismatch"
    if unavailable_types or ambiguous:
        return "partial"
    return "matched"


def _merged_fields(header: RecordType, dwarf: RecordType) -> list[TypeField]:
    """*header*'s fields with offset/bitfield data filled in from *dwarf*.

    A field that already carries an ``offset_bits``, or has no DWARF
    counterpart by name, is kept exactly as the header parser produced it.
    """
    dwarf_fields_by_name = {f.name: f for f in dwarf.fields}
    merged: list[TypeField] = []
    for f in header.fields:
        df = dwarf_fields_by_name.get(f.name)
        if f.offset_bits is not None or df is None:
            merged.append(f)
            continue
        merged.append(
            replace(
                f,
                offset_bits=df.offset_bits,
                is_bitfield=df.is_bitfield,
                bitfield_bits=df.bitfield_bits,
            )
        )
    return merged


def _backfilled_record(header: RecordType, dwarf: RecordType) -> RecordType:
    """*header* with every layout attribute it lacks taken from *dwarf*.

    Purely additive: an attribute the header backend already computed always
    wins, so this is a no-op for a layout-aware backend (castxml) and a fill-in
    for a layout-blind one (clang).

    ADR-063 Phase 0: `replace()` re-invokes `RecordType.__post_init__` with
    EVERY field of `header`, not just the ones this function overrides —
    including `header`'s own (pre-backfill) `vtable_fact`/
    `vptr_offset_bits_fact` when `vtable`/`vptr_offset_bits` themselves ARE
    being replaced with dwarf's value below. `__post_init__`'s "explicit
    Fact wins" rule would then silently revert the just-backfilled scalar
    back to `header`'s own (pre-backfill) value (Codex review, confirmed
    against a real repro) — `replace_with_fact_sync` derives and passes the
    matching `Fact.present(...)` sibling alongside each, so the two cannot
    disagree.
    """
    return replace_with_fact_sync(
        header,
        size_bits=dwarf.size_bits,
        alignment_bits=dwarf.alignment_bits,
        fields=_merged_fields(header, dwarf),
        vtable=legacy_view(header.vtable_fact, [])
        or legacy_view(dwarf.vtable_fact, []),
        # Whichever side's *value* wins above must also supply its own Fact
        # status -- the same rule the vptr_offset_bits_fact/data_size_bits_
        # fact/is_standard_layout_fact/is_trivially_copyable_fact kwargs
        # below already apply, extended to vtable now that a producer can
        # emit something other than Fact.present(...) for it (ADR-063 Phase
        # 5B / T9 DWARF per-TU completeness slice: dwarf.vtable_fact can be
        # Fact.partial(...)). Without this, replace_with_fact_sync's default
        # derivation would stamp Fact.present(final_value) unconditionally,
        # silently promoting a known-incomplete dwarf.vtable_fact to
        # confirmed-complete the instant it survives this backfill -- Codex
        # review, PR #1213, reproducing the exact fabrication that slice
        # exists to close, for any ELF dump combining the clang header
        # frontend with DWARF layout backfill.
        vtable_fact=(
            header.vtable_fact
            if legacy_view(header.vtable_fact, [])
            else dwarf.vtable_fact
        ),
        vptr_offset_bits=(
            legacy_view(header.vptr_offset_bits_fact, None)
            if legacy_view(header.vptr_offset_bits_fact, None) is not None
            else legacy_view(dwarf.vptr_offset_bits_fact, None)
        ),
        # Whichever side's *value* wins above must also supply its own Fact
        # status -- otherwise replace_with_fact_sync's default derivation
        # would stamp Fact.present(...) even when the surviving value is
        # still header's own PARTIAL heuristic, silently promoting it to a
        # confirmed determination it never became (Codex review, PR #909).
        vptr_offset_bits_fact=(
            header.vptr_offset_bits_fact
            if legacy_view(header.vptr_offset_bits_fact, None) is not None
            else dwarf.vptr_offset_bits_fact
        ),
        base_offsets=header.base_offsets or dwarf.base_offsets,
        # ADR-063 Phase 5: same "surviving value's own Fact status" rule as
        # vptr_offset_bits_fact above, now that these three also carry a
        # Fact[...] sibling -- without an explicit *_fact kwarg here,
        # replace_with_fact_sync would derive Fact.present(final_value)
        # unconditionally, which is wrong whenever the surviving value is
        # header's own not-yet-determined None (header.data_size_bits_fact
        # already correctly reads not_collected() in that case; stamping
        # present(None) over it would fabricate a confirmed determination
        # that was never made). dwarf never populates these three fields
        # (dwarf_snapshot.py's own comment), so dwarf.*_fact is always
        # not_collected() too -- passing it through on that branch is
        # exactly as inert as the plain-value ternary already is.
        data_size_bits=(
            header.data_size_bits
            if header.data_size_bits is not None
            else dwarf.data_size_bits
        ),
        data_size_bits_fact=(
            header.data_size_bits_fact
            if header.data_size_bits is not None
            else dwarf.data_size_bits_fact
        ),
        is_standard_layout=(
            header.is_standard_layout
            if header.is_standard_layout is not None
            else dwarf.is_standard_layout
        ),
        is_standard_layout_fact=(
            header.is_standard_layout_fact
            if header.is_standard_layout is not None
            else dwarf.is_standard_layout_fact
        ),
        is_trivially_copyable=(
            header.is_trivially_copyable
            if header.is_trivially_copyable is not None
            else dwarf.is_trivially_copyable
        ),
        is_trivially_copyable_fact=(
            header.is_trivially_copyable_fact
            if header.is_trivially_copyable is not None
            else dwarf.is_trivially_copyable_fact
        ),
    )


def backfill_dwarf_layout(
    header_types: list[RecordType],
    dwarf_types: list[RecordType],
    odr_conflicts: Mapping[str, Sequence[StructLayout]] | None = None,
) -> tuple[list[RecordType], DwarfLayoutCoherence | None]:
    """Fill in missing struct/class layout on header-parsed types from DWARF.

    A header record is paired with a DWARF record under the one matching
    rule the snapshot-level debug-type join also uses
    (:func:`abicheck.model.debug_type_match.match_header_records`): the
    DWARF name must *equal* the header record's qualified spelling
    (``qualified_name or name``), no layout fact both sides carry may
    contradict it (union-ness, size, per-field offset), and the pair must be
    mutually unique -- two header records sharing a spelling, or two
    surviving DWARF records, leave the record unfilled. There is no
    bare-name or last-``::``-segment fallback: a same-leaf record in another
    scope is a different entity, however plausible its field names look.

    Purely additive: a record that already carries ``size_bits`` (castxml,
    which computes layout itself), an opaque forward declaration (its blank
    layout *is* the header's answer), and a class-template pattern (no single
    layout exists) are left untouched.

    Returns ``(backfilled_types, coherence)``. *coherence* is observational
    bookkeeping over the same decisions: ``mismatched`` names an eligible
    record whose same-spelled DWARF record(s) all contradicted its layout,
    ``ambiguous`` one the rule could not resolve to a single pair,
    ``unavailable_types`` one with no same-spelled DWARF record at all. It is
    ``None`` when *dwarf_types* is empty (a no-op): only ``dumper.py`` knows
    whether that means "castxml, not a coherence question" or "clang, but
    no DWARF" -- see :func:`resolve_snapshot_layout_coherence`.

    *odr_conflicts* (``DwarfMetadata.struct_odr_conflicts``) holds the
    further, layout-distinct definitions other CUs gave a name; the DWARF
    snapshot builder behind :func:`dwarf_layout_types_or_empty` keeps one
    record per name and drops them. They are candidates like any other, so
    a header record two compatible definitions could describe is
    ``ambiguous`` -- the state the snapshot-level join reports for the same
    inputs -- rather than matched against whichever definition was kept.
    """
    if not dwarf_types:
        return header_types, None
    variants = [v for vs in (odr_conflicts or {}).values() for v in vs]
    sources = [*dwarf_types, *(_record_from_layout(v) for v in variants)]
    matches = match_header_records(
        header_types, [DebugRecordFacts.from_record_type(t) for t in sources]
    )
    matched: list[str] = []
    mismatched: list[str] = []
    unavailable_types: list[str] = []
    ambiguous: list[str] = []

    out: list[RecordType] = []
    for t, m in zip(header_types, matches):
        if t.size_bits is not None or t.is_opaque or t.is_template_pattern:
            out.append(t)
            continue
        if m.state is JoinState.MATCHED and m.debug_index is not None:
            matched.append(t.name)
            out.append(_backfilled_record(t, sources[m.debug_index]))
            continue
        out.append(t)
        if m.state is JoinState.AMBIGUOUS:
            ambiguous.append(t.name)
        elif m.layout_conflict:
            mismatched.append(t.name)
        else:
            unavailable_types.append(t.name)
    coherence = DwarfLayoutCoherence(
        status=_coherence_status(
            mismatched=mismatched,
            unavailable_types=unavailable_types,
            ambiguous=ambiguous,
        ),
        matched=tuple(matched),
        mismatched=tuple(mismatched),
        unavailable_types=tuple(unavailable_types),
        ambiguous=tuple(ambiguous),
    )
    return out, coherence


def resolve_snapshot_layout_coherence(
    *, is_clang_backend: bool, coherence: DwarfLayoutCoherence | None
) -> tuple[str | None, tuple[str, ...]]:
    """Turn a :func:`backfill_dwarf_layout` call's result into the two
    ``AbiSnapshot`` fields ``dwarf_layout_coherence``/
    ``dwarf_layout_coherence_mismatches`` (P0 evidence-coherence audit).

    *coherence* is ``None`` exactly when this dump's ``dwarf_types`` was
    empty, which happens for two semantically different reasons only the
    caller (``dumper.py``) can tell apart -- ``dwarf_layout_types_or_empty()``
    itself folds "castxml backend (layout already computed directly, not a
    coherence question)" and "clang backend but no usable DWARF at all (a
    real 'unavailable' state)" into the same empty-list result. Split out of
    ``dumper.py`` to keep that module under the AI-readiness file-size cap.
    """
    if not is_clang_backend:
        return None, ()
    if coherence is None:
        return "unavailable", ()
    return coherence.status, coherence.mismatched


def compiled_packed_bitfields(
    records: list[RecordType], metadata: DwarfMetadata
) -> list[RecordType]:
    """Use a compiled layout for a corroborated packed bit-field struct.

    At ``-fpack-struct=1`` Clang (and CastXML) rounds an unnamed zero-width
    barrier up to its type's allocation unit; GCC can round to a byte instead.
    Compare the entire named member sequence including widths and type
    spellings before using any physical offset.
    """
    from collections import Counter

    counts = Counter(record.qualified_name or record.name for record in records)
    result = list(records)
    parents: dict[str, set[int]] = {}
    pending = []
    for i, record in enumerate(records):
        if any(field.is_bitfield for field in record.fields):
            pending.append(i)
        for member_field in record.fields:
            # CastXML prints named records directly; DWARF may retain the C tag.
            member = member_field.type.removeprefix("struct ").partition("[")[0].strip()
            parents.setdefault(member, set()).add(i)
    visited = set()
    while pending:
        i = pending.pop()
        if i in visited:
            continue
        visited.add(i)
        record = records[i]
        key = record.qualified_name or record.name
        if counts[key] != 1 or key in metadata.struct_odr_conflicts:
            continue
        layout = metadata.structs.get(key)
        if (
            layout is None
            or layout.is_union
            or not layout.byte_size
            or record.kind != "struct"
            or legacy_view(record.bases_fact, [])
            or legacy_view(record.virtual_bases_fact, [])
            or len(layout.fields) != len(record.fields)
        ):
            continue
        pairs = list(zip(record.fields, layout.fields, strict=True))
        if not all(
            h.name
            and h.name == d.name
            and h.type == d.type_name
            and (h.bitfield_bits or 0) == d.bit_size
            and d.byte_offset is not None
            for h, d in pairs
        ):
            continue
        compiled = _record_from_layout(layout)
        if compiled.size_bits == record.size_bits and all(
            h.offset_bits == d.offset_bits
            for h, d in zip(record.fields, compiled.fields, strict=True)
        ):
            continue
        result[i] = replace_with_fact_sync(
            record,
            size_bits=compiled.size_bits,
            # These plain C records have no base-subobject tail padding reuse.
            data_size_bits=compiled.size_bits,
            fields=[
                replace(h, offset_bits=d.offset_bits)
                for h, d in zip(record.fields, compiled.fields, strict=True)
            ],
        )
        pending.extend(parents.get(key, ()))
    return result


def _packs_bitfields_unlike_the_header_compiler(
    ast_producer: str | None, toolchain: ToolchainInfo
) -> bool:
    """Whether the header layout came from the other compiler family than the
    binary, for a build that may be packed.

    CastXML lays records out as Clang does. GCC records ``-fpack-struct`` in
    its producer string, so its absence there is an answer; Clang records no
    switches, so for a Clang build only a producer that does record them can
    say the build was not packed.
    """
    if ast_producer == "castxml":
        return toolchain.compiler == "GCC" and "-fpack-struct=1" in toolchain.abi_flags
    if ast_producer == "gcc-experimental":
        return toolchain.compiler == "clang" and (
            not toolchain.records_switches or "-fpack-struct=1" in toolchain.abi_flags
        )
    return False


def _unsigned_fields(
    record: RecordType, layout: StructLayout
) -> list[TypeField] | None:
    """Only restate a sign when the entire named member sequence agrees."""
    if (
        record.kind != "struct"
        or layout.is_union
        or not layout.byte_size
        or record.size_bits != 8 * layout.byte_size
        or len(record.fields) != len(layout.fields)
    ):
        return None
    fields = []
    for h, d in zip(record.fields, layout.fields, strict=True):
        if (
            not h.name
            or h.name != d.name
            or h.is_bitfield != bool(d.bit_size)
            or (h.bitfield_bits or 0) != d.bit_size
            or d.byte_offset is None
            or h.offset_bits != 8 * d.byte_offset + d.bit_offset
        ):
            return None
        if h.type == d.type_name:
            fields.append(h)
            continue
        fact = d.type_abi_fact
        if (
            h.type != "int"
            or d.type_name != "unsigned int"
            or not 1 <= d.bit_size <= 32
            or fact is None
            or fact.encoding != FundamentalEncoding.UNSIGNED
            or fact.size != 4
        ):
            return None
        fields.append(replace(h, type=d.type_name, type_abi_fact=Fact.present(fact)))
    return fields


def compiled_unsigned_bitfields(
    records: list[RecordType], metadata: DwarfMetadata
) -> list[RecordType]:
    """Recover GCC's effective plain int sign from an unambiguous C definition.

    Both header parsers can render a plain int field as signed even when
    -funsigned-bitfields governed the DSO. The switch alone cannot decide
    this: explicitly signed fields in the same unit remain signed.
    """
    from collections import Counter

    counts = Counter(record.qualified_name or record.name for record in records)
    result = list(records)
    for i, record in enumerate(records):
        key = record.qualified_name or record.name
        if counts[key] != 1 or key in metadata.struct_odr_conflicts:
            continue
        layout = metadata.structs.get(key)
        if layout is not None:
            fields = _unsigned_fields(record, layout)
            if fields is not None and fields != record.fields:
                result[i] = replace(record, fields=fields)
    return result


def reconcile_packed_c_layout(
    ast_result: ElfHeaderAstResult,
    records: list[RecordType],
    dwarf_meta: DwarfMetadata,
    dwarf_adv: AdvancedDwarfMetadata | None,
    lang: str | None,
    debug_format: str | None,
) -> tuple[list[RecordType], SemanticIR | None]:
    """Reconcile header and IR sizes for a host packed C build whose headers
    were laid out by the other compiler family."""
    header_ir = ast_result.semantic_ir
    if (
        lang == "c"
        and ast_result.frontend_context_kind != "device"
        and debug_format not in ("btf", "ctf")
        and dwarf_adv is not None
        and _packs_bitfields_unlike_the_header_compiler(
            ast_result.ast_producer, dwarf_adv.toolchain
        )
    ):
        records = compiled_packed_bitfields(records, dwarf_meta)
        from ..model.semantic_ir_record_layout import with_restated_record_layout

        header_ir = with_restated_record_layout(header_ir, ast_result.types, records)
    return records, header_ir


def reconcile_c_bitfields(
    ast_result: ElfHeaderAstResult,
    records: list[RecordType],
    dwarf_meta: DwarfMetadata,
    dwarf_adv: AdvancedDwarfMetadata | None,
    lang: str | None,
    debug_format: str | None,
) -> tuple[ElfHeaderAstResult, list[RecordType]]:
    """Keep the resolved slot and the field used for comparison in sync."""
    from ..model.resolved_type import FIELD_SLOT, slot_key

    records, header_ir = reconcile_packed_c_layout(
        ast_result, records, dwarf_meta, dwarf_adv, lang, debug_format
    )
    if header_ir is not ast_result.semantic_ir:
        ast_result = replace(ast_result, semantic_ir=header_ir)
    if (
        lang in (None, "c", "C")
        and ast_result.frontend_context_kind != "device"
        and debug_format not in ("btf", "ctf")
        and dwarf_adv is not None
        and dwarf_adv.toolchain.compiler == "GCC"
        and dwarf_adv.toolchain.producer_string.startswith("GNU C")
        and not dwarf_adv.toolchain.producer_string.startswith("GNU C++")
        and "-funsigned-bitfields" in dwarf_adv.toolchain.producer_string.split()
    ):
        compiled = compiled_unsigned_bitfields(records, dwarf_meta)
        if ast_result.resolved_slot_types:
            slots = dict(ast_result.resolved_slot_types)
            for before, after in zip(records, compiled, strict=True):
                if before is after:
                    continue
                owner = after.qualified_name or after.name
                for old, new in zip(before.fields, after.fields, strict=True):
                    key = slot_key(FIELD_SLOT, owner, new.name)
                    if old.type != new.type and key in slots:
                        slots[key] = new.type
            ast_result = replace(ast_result, resolved_slot_types=slots)
        return ast_result, compiled
    return ast_result, records
