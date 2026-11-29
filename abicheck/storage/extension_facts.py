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

"""ADR-062 D19: write and read a declared extension fact on a snapshot.

The value lives on the snapshot's D14 carriers (`wire_extensions`), in the
``extensions`` map of its section's header, never on a domain-model field
(ADR-063 D8). So it is written back on every re-save -- by this build and by
an older one that does not know it -- is inside the evidence digest, and
travels with ``dataclasses.replace``/copy/pickle like every other carrier.

:func:`read_extension_fact` returns a `Fact`:

* ``PRESENT`` -- the stored value, decoded;
* ``NOT_COLLECTED`` -- the section header holds no value for it (a writer
  that predates the fact, or one that did not produce it);
* ``FAILED`` -- the fact's section is blocked for this reader, or the stored
  value does not decode; the diagnostic says which.
"""

from __future__ import annotations

from typing import Any, TypeVar

from ..errors import SnapshotError
from ..model.availability import FactStatus
from ..model.export_read import ExportReadState
from ..model.fact import Fact
from ..model.vocabulary import ScopeOrigin
from .canonical import canonical_form
from .extension_fact_catalog import (
    BINARY_PURITY,
    BINARY_SHA256,
    CU_STACK_PROTECTOR,
    CXX_CONCEPT_CONSTRAINTS,
    CXX_CONCEPT_HEADER_SCAN,
    CXX_TEMPLATE_DEFAULTS,
    ELF_RTTI_ACCESS,
    ELF_VTT_ENTRIES,
    EXPORT_READ,
    EXTENSION_FACTS,
    FINAL_MEMBER_FUNCTIONS,
    LEGACY_BITFIELD_UNITS,
    MACHO_OBJECT_SIZES,
    NOEXCEPT_UNOBSERVED,
    PLAIN_CHAR_ENCODINGS,
    RECORD_CALL_TRAITS,
    STD_REEXPORTS,
    TYPEDEF_ORIGINS,
    ExtensionFact,
    ExtensionFactRegistry,
    ReaderSemantics,
)
from .wire_extensions import (
    EXTENSIONS_KEY,
    MUST_UNDERSTAND_KEY,
    WireExtensions,
    attach,
    extensions_of,
)

__all__ = [
    "apply_export_read_fact",
    "apply_model_extension_facts",
    "decode_noexcept_unobserved",
    "encode_noexcept_unobserved",
    "read_extension_fact",
    "sync_export_read_fact",
    "sync_model_extension_facts",
    "write_extension_fact",
]

T = TypeVar("T")


def _blocked_reason(snap: Any, section: str) -> str | None:
    for kind, reason in getattr(snap, "unreadable_sections", ()):
        if kind == section:
            return str(reason)
    return None


def write_extension_fact(
    snap: Any,
    fact: ExtensionFact[T],
    value: T,
    *,
    registry: ExtensionFactRegistry = EXTENSION_FACTS,
) -> None:
    """Record *value* for *fact* on *snap*, to be written in its section's
    header ``extensions`` map, naming the fact in the section's (or the
    document's) ``must_understand`` list when its semantics require it for
    this value. Overwrites an earlier value, including its
    ``must_understand`` entry.

    *fact* must be declared in *registry* (this build's catalog unless a
    caller states a newer one): an undeclared name has no stated reader
    semantics, which is the decision this API exists to force.
    """
    if fact not in registry:
        raise ValueError(
            f"extension fact {getattr(fact, 'name', fact)!r} is not declared in "
            "the extension fact catalog (storage/extension_fact_catalog.py)"
        )
    blocked = _blocked_reason(snap, fact.section)
    if blocked is not None:
        raise ValueError(
            f"cannot write extension fact {fact.name!r}: its section is not "
            f"decoded here ({blocked})"
        )
    encoded = canonical_form(fact.encode(value))
    needs = fact.needs_understanding(value)
    ext = extensions_of(snap)
    if ext is None:
        ext = WireExtensions()
        attach(snap, ext)
    extras = ext.header_extras.setdefault(fact.section, {})
    stored = dict(extras.get(EXTENSIONS_KEY, {}))
    stored[fact.name] = encoded
    extras[EXTENSIONS_KEY] = {k: stored[k] for k in sorted(stored)}
    section_names = set(extras.get(MUST_UNDERSTAND_KEY, ()))
    document_names = set(ext.document_must_understand)
    section_names.discard(fact.name)
    document_names.discard(fact.name)
    if needs and fact.semantics is ReaderSemantics.SECTION_MUST_UNDERSTAND:
        section_names.add(fact.name)
    if needs and fact.semantics is ReaderSemantics.DOCUMENT_MUST_UNDERSTAND:
        document_names.add(fact.name)
    if section_names:
        extras[MUST_UNDERSTAND_KEY] = sorted(section_names)
    else:
        extras.pop(MUST_UNDERSTAND_KEY, None)
    ext.document_must_understand = sorted(document_names)


def read_extension_fact(snap: Any, fact: ExtensionFact[T]) -> Fact[T]:
    """The stored value of *fact* on *snap* as a `Fact` (see the module
    docstring for the three outcomes)."""
    blocked = _blocked_reason(snap, fact.section)
    if blocked is not None:
        return Fact.failed(
            f"extension fact {fact.name!r} unreadable: {blocked}",
            producer=None,
        )
    ext = extensions_of(snap)
    extras = ext.header_extras.get(fact.section, {}) if ext is not None else {}
    stored = extras.get(EXTENSIONS_KEY, {})
    if fact.name not in stored:
        return Fact.not_collected()
    try:
        value = fact.decode(stored[fact.name])
    except (TypeError, ValueError) as exc:
        return Fact.failed(
            f"extension fact {fact.name!r} does not decode: {exc}", producer=None
        )
    return Fact.present(value)


_PLATFORMS = ("elf", "pe", "macho")


def _platform_blocks(snap: Any) -> dict[str, Any]:
    return {p: m for p in _PLATFORMS if (m := getattr(snap, p, None)) is not None}


def sync_export_read_fact(snap: Any) -> None:
    """Record *snap*'s platform blocks' ``export_read`` as the
    :data:`~.extension_fact_catalog.EXPORT_READ` fact (ADR-079), so every
    write and the evidence digest carry it.

    A no-op when no block records its read (all ``unrecorded``): there is
    nothing to say, and a fact a loaded document already carries is kept.
    Otherwise the value lists every block that is not ``complete``. Each
    write path and the digest call this first; it is idempotent.
    """
    blocks = _platform_blocks(snap)
    states = {
        p: ExportReadState(getattr(m, "export_read", ExportReadState.UNRECORDED))
        for p, m in blocks.items()
    }
    if all(s is ExportReadState.UNRECORDED for s in states.values()):
        return
    if _blocked_reason(snap, EXPORT_READ.section) is not None:
        return
    value = {p: s.value for p, s in states.items() if s is not ExportReadState.COMPLETE}
    write_extension_fact(snap, EXPORT_READ, value)


def macho_sizes_would_be_lost(snap: Any) -> bool:
    """Whether *snap* holds Mach-O size state a flat document cannot carry.

    Read-only, so a flat encoder can refuse without touching the caller's
    snapshot: a derivation flag or any export size or closer is state that
    lives only in the MACHO_OBJECT_SIZES extension fact.
    """
    macho = _platform_blocks(snap).get("macho")
    if macho is None:
        return False
    if getattr(macho, "sizes_derived", None) is not None:
        return True
    return any(
        exp.size is not None or exp.size_bound_by is not None for exp in macho.exports
    )


def sync_macho_sizes_fact(snap: Any) -> None:
    """Record the Mach-O object-size derivation as MACHO_OBJECT_SIZES.

    Written when the Mach-O block recorded its derivation flag or any size, so
    each survives the round trip on its own. Each row names an
    export by its position in the block's export list.
    """
    macho = _platform_blocks(snap).get("macho")
    if macho is None:
        return
    derived = getattr(macho, "sizes_derived", None)
    rows = [
        [index, exp.size, exp.size_bound_by]
        for index, exp in enumerate(macho.exports)
        if exp.size is not None or exp.size_bound_by is not None
    ]
    blocked = _blocked_reason(snap, MACHO_OBJECT_SIZES.section) is not None
    if derived is None and not rows:
        # A cleared model state claims no value: a fact loaded earlier must not
        # be re-saved and restore sizes the caller removed.
        if not blocked:
            _drop_extension_fact(snap, MACHO_OBJECT_SIZES)
        return
    if blocked:
        return
    write_extension_fact(snap, MACHO_OBJECT_SIZES, {"derived": derived, "sizes": rows})


def apply_macho_sizes_fact(snap: Any) -> None:
    """The inverse on load: a present fact sets each listed export's size and
    closer and marks the derivation as run. Absent (an older writer, or the
    derivation never ran) the sizes stay None and ``sizes_derived`` stays
    unset, so the layout gate declines the Mach-O side. A present value that
    does not decode is refused rather than read as "not derived"."""
    macho = _platform_blocks(snap).get("macho")
    if macho is None:
        return
    fact = read_extension_fact(snap, MACHO_OBJECT_SIZES)
    if fact.status is FactStatus.NOT_COLLECTED:
        return
    if fact.status is not FactStatus.PRESENT or fact.value is None:
        if _blocked_reason(snap, MACHO_OBJECT_SIZES.section) is not None:
            return
        raise SnapshotError(
            "snapshot's macho_object_sizes extension fact is unreadable: "
            + "; ".join(str(d) for d in fact.diagnostics)
        )
    for index, size, closer in fact.value["sizes"]:
        if index >= len(macho.exports):
            raise SnapshotError(
                f"macho_object_sizes names export {index} of {len(macho.exports)}"
            )
        macho.exports[index].size = size
        macho.exports[index].size_bound_by = closer
    macho.sizes_derived = fact.value["derived"]


def sync_vtt_entries_fact(snap: Any) -> None:
    """Record ``ElfMetadata.vtt_entries`` as ELF_VTT_ENTRIES. A map that was
    never read (None) claims nothing: a fact loaded earlier is dropped so it
    cannot restore entries the caller cleared."""
    elf = _platform_blocks(snap).get("elf")
    entries = getattr(elf, "vtt_entries", None) if elf is not None else None
    blocked = _blocked_reason(snap, ELF_VTT_ENTRIES.section) is not None
    if entries is None:
        if not blocked:
            _drop_extension_fact(snap, ELF_VTT_ENTRIES)
        return
    if blocked:
        return
    value = {
        name: [None if t is None else [t.table, t.offset] for t in targets]
        for name, targets in entries.items()
    }
    write_extension_fact(snap, ELF_VTT_ENTRIES, value)


def apply_vtt_entries_fact(snap: Any) -> None:
    """The inverse on load. Absent (an older writer, a non-x86-64 image) the
    map stays None -- unknown. A value that does not decode is refused rather
    than read as "no VTT entries"."""
    from ..model.elf_facts import VttEntryTarget

    elf = _platform_blocks(snap).get("elf")
    if elf is None:
        return
    fact = read_extension_fact(snap, ELF_VTT_ENTRIES)
    if fact.status is FactStatus.NOT_COLLECTED:
        return
    if fact.status is not FactStatus.PRESENT or fact.value is None:
        if _blocked_reason(snap, ELF_VTT_ENTRIES.section) is not None:
            return
        raise SnapshotError(
            "snapshot's elf_vtt_entries extension fact is unreadable: "
            + "; ".join(str(d) for d in fact.diagnostics)
        )
    elf.vtt_entries = {
        name: tuple(
            None if row is None else VttEntryTarget(table=row[0], offset=row[1])
            for row in rows
        )
        for name, rows in fact.value.items()
    }


def apply_export_read_fact(snap: Any) -> None:
    """Set each loaded platform block's ``export_read`` from the stored fact:
    a listed platform reads its state, an unlisted one ``complete``. With no
    fact (or a ``binary`` section this build cannot read) the blocks keep
    ``unrecorded``. A value that does not decode is refused: reading it as
    complete is the false-clean path the fact exists to close."""
    fact = read_extension_fact(snap, EXPORT_READ)
    if fact.status is FactStatus.NOT_COLLECTED:
        return
    if fact.status is not FactStatus.PRESENT or fact.value is None:
        if _blocked_reason(snap, EXPORT_READ.section) is not None:
            return
        raise SnapshotError(
            "snapshot's export_read extension fact is unreadable: "
            + "; ".join(str(d) for d in fact.diagnostics)
        )
    for platform, meta in _platform_blocks(snap).items():
        meta.export_read = ExportReadState(fact.value.get(platform, "complete"))


def _dwarf_layout_variants(snap: Any) -> dict[tuple[str, int], Any]:
    layout = snap.declarations.debug_layout
    if layout is None:
        return {}
    variants = {(name, 0): record for name, record in layout.structs.items()}
    for name, records in layout.struct_odr_conflicts.items():
        for index, record in enumerate(records, start=1):
            variants[name, index] = record
    return variants


def _sync_bitfield_units(snap: Any) -> None:
    if _blocked_reason(snap, LEGACY_BITFIELD_UNITS.section) is not None:
        return
    units = [
        [name, variant, index, field.legacy_unit_bytes]
        for (name, variant), record in sorted(_dwarf_layout_variants(snap).items())
        for index, field in enumerate(record.fields)
        if field.legacy_unit_bytes is not None
    ]
    if units:
        write_extension_fact(snap, LEGACY_BITFIELD_UNITS, units)
    else:
        _drop_extension_fact(snap, LEGACY_BITFIELD_UNITS)


def _apply_bitfield_units(snap: Any) -> None:
    if _blocked_reason(snap, LEGACY_BITFIELD_UNITS.section) is not None:
        return
    fact = read_extension_fact(snap, LEGACY_BITFIELD_UNITS)
    if fact.status is FactStatus.NOT_COLLECTED:
        return
    if not fact.is_present or fact.value is None:
        raise SnapshotError("unreadable DWARF bit-field units")
    variants = _dwarf_layout_variants(snap)
    for name, variant, index, unit in fact.value:
        record = variants.get((name, variant))
        if (
            record is None
            or index >= len(record.fields)
            or not record.fields[index].bit_size
        ):
            raise SnapshotError("DWARF bit-field unit refers to a missing member")
        record.fields[index].legacy_unit_bytes = unit


def sync_model_extension_facts(snap: Any) -> None:
    """Record every model field this build persists as an extension fact:
    ADR-079's ``export_read`` and ``cxx_concept_header_scan``. Each write
    path and the evidence digest call this first; it is idempotent."""
    sync_export_read_fact(snap)
    sync_macho_sizes_fact(snap)
    elf = _platform_blocks(snap).get("elf")
    if elf is not None and _blocked_reason(snap, ELF_RTTI_ACCESS.section) is None:
        if elf.rtti_access is None:
            _drop_extension_fact(snap, ELF_RTTI_ACCESS)
        else:
            write_extension_fact(snap, ELF_RTTI_ACCESS, elf.rtti_access)
    sync_vtt_entries_fact(snap)
    _sync_binary_sha256(snap)
    # Before the early return below: its section is not this fact's, and a
    # blocked one must not leave a stale or missing typedef_origins fact.
    _sync_typedef_origins(snap)
    _sync_std_reexports(snap)
    _sync_binary_purity(snap)
    scan = getattr(snap, "cxx_concept_header_scan", None)
    if _blocked_reason(snap, CXX_CONCEPT_HEADER_SCAN.section) is not None:
        return
    if isinstance(scan, bool):
        write_extension_fact(snap, CXX_CONCEPT_HEADER_SCAN, scan)
    elif scan is None:
        _drop_extension_fact(snap, CXX_CONCEPT_HEADER_SCAN)
    table = getattr(snap, "cxx_concept_constraints", None)
    if isinstance(table, dict):
        write_extension_fact(snap, CXX_CONCEPT_CONSTRAINTS, table)
    elif table is None:
        _drop_extension_fact(snap, CXX_CONCEPT_CONSTRAINTS)
    defaults = getattr(snap, "cxx_template_defaults", None)
    if isinstance(defaults, dict):
        write_extension_fact(snap, CXX_TEMPLATE_DEFAULTS, defaults)
    elif defaults is None:
        _drop_extension_fact(snap, CXX_TEMPLATE_DEFAULTS)
    advanced = snap.declarations.debug_advanced
    if _blocked_reason(snap, PLAIN_CHAR_ENCODINGS.section) is None:
        if advanced is not None and advanced.plain_char_encodings:
            write_extension_fact(
                snap, PLAIN_CHAR_ENCODINGS, sorted(advanced.plain_char_encodings)
            )
        else:
            _drop_extension_fact(snap, PLAIN_CHAR_ENCODINGS)
    census = getattr(snap, "cu_stack_protector", None)
    if isinstance(census, dict) and census:
        write_extension_fact(snap, CU_STACK_PROTECTOR, census)
    elif not census:
        # None or {}: no unit is claimed, so a stale stored census must go.
        _drop_extension_fact(snap, CU_STACK_PROTECTOR)
    _sync_bitfield_units(snap)
    encode_noexcept_unobserved(snap)
    _sync_final_member_functions(snap)
    if _blocked_reason(snap, RECORD_CALL_TRAITS.section) is None:
        traits: dict[str, bool] = {}
        seen = set()
        for record in snap.declarations.types:
            key = record.qualified_name or record.name
            if key in seen:
                traits.pop(key, None)
            elif record.trivial_for_calls is not None:
                traits[key] = record.trivial_for_calls
            seen.add(key)
        if traits:
            write_extension_fact(snap, RECORD_CALL_TRAITS, traits)
        else:
            _drop_extension_fact(snap, RECORD_CALL_TRAITS)


def _sync_typedef_origins(snap: Any) -> None:
    """Write ``typedef_origins`` (unknown entries omitted: absent reads as
    unknown), or drop a stale one when nothing was classified."""
    if _blocked_reason(snap, TYPEDEF_ORIGINS.section) is not None:
        return
    origins = getattr(snap, "typedef_origins", None) or {}
    known = {k: str(o) for k, o in origins.items() if o is not ScopeOrigin.UNKNOWN}
    if known:
        write_extension_fact(snap, TYPEDEF_ORIGINS, known)
    else:
        _drop_extension_fact(snap, TYPEDEF_ORIGINS)


def _sync_std_reexports(snap: Any) -> None:
    """Write ``std_reexports`` -- an empty map too, which records "modelled,
    none declared" -- or drop a stale fact when it was not modelled."""
    if _blocked_reason(snap, STD_REEXPORTS.section) is not None:
        return
    table = getattr(snap, "std_reexports", None)
    if isinstance(table, dict):
        write_extension_fact(snap, STD_REEXPORTS, table)
    else:
        _drop_extension_fact(snap, STD_REEXPORTS)


def _apply_std_reexports(snap: Any) -> None:
    """Restore ``std_reexports``. Missing or blocked leaves it ``None`` (not
    modelled); a stored value that does not decode is refused rather than
    read as that."""
    fact = read_extension_fact(snap, STD_REEXPORTS)
    if fact.status is FactStatus.PRESENT and isinstance(fact.value, dict):
        snap.std_reexports = dict(fact.value)
        return
    if fact.status is FactStatus.NOT_COLLECTED:
        return
    if _blocked_reason(snap, STD_REEXPORTS.section) is not None:
        return
    raise SnapshotError(
        "snapshot's std_reexports extension fact is unreadable: "
        + "; ".join(str(d) for d in fact.diagnostics)
    )


def _apply_typedef_origins(snap: Any) -> None:
    """Restore ``typedef_origins``. Missing or blocked leaves it ``None``
    (every typedef origin unknown, never private); a stored value that does
    not decode is refused rather than read as that unknown."""
    fact = read_extension_fact(snap, TYPEDEF_ORIGINS)
    if fact.status is FactStatus.PRESENT and isinstance(fact.value, dict):
        snap.typedef_origins = {k: ScopeOrigin(v) for k, v in fact.value.items()}
        return
    if fact.status is FactStatus.NOT_COLLECTED:
        return
    if _blocked_reason(snap, TYPEDEF_ORIGINS.section) is not None:
        return
    raise SnapshotError(
        "snapshot's typedef_origins extension fact is unreadable: "
        + "; ".join(str(d) for d in fact.diagnostics)
    )


def _sync_binary_sha256(snap: Any) -> None:
    """Write ``binary_sha256`` on the ``binary`` section, or drop a stale one
    when the field was reset to ``None``."""
    if _blocked_reason(snap, BINARY_SHA256.section) is not None:
        return
    digest = getattr(snap, "binary_sha256", None)
    if isinstance(digest, str):
        write_extension_fact(snap, BINARY_SHA256, digest)
    else:
        _drop_extension_fact(snap, BINARY_SHA256)


def _apply_binary_sha256(snap: Any) -> None:
    """Restore ``binary_sha256``. Missing, blocked or undecodable leaves it
    ``None``: an unknown identity proves no identical-input exemption, which
    is the conservative answer, so unlike the facts below a bad value is not
    refused."""
    fact = read_extension_fact(snap, BINARY_SHA256)
    if fact.status is FactStatus.PRESENT and isinstance(fact.value, str):
        snap.binary_sha256 = fact.value


def _unobserved_noexcept(snap: Any) -> list[str]:
    decls = getattr(snap, "declarations", None)
    return sorted(
        {
            f.mangled
            for f in getattr(decls, "functions", ())
            if f.is_noexcept_fact is not None
            and f.is_noexcept_fact.status is FactStatus.NOT_COLLECTED
        }
    )


def encode_noexcept_unobserved(snap: Any) -> None:
    """The side table of ``Function.is_noexcept_fact``: the functions whose
    specification was not observed, as :data:`NOEXCEPT_UNOBSERVED` (the
    per-function key is not written; ``fact_codec.encode_fact_fields`` drops
    it). Dropped when there is none."""
    if _blocked_reason(snap, NOEXCEPT_UNOBSERVED.section) is not None:
        return
    names = _unobserved_noexcept(snap)
    if names:
        write_extension_fact(snap, NOEXCEPT_UNOBSERVED, names)
    else:
        _drop_extension_fact(snap, NOEXCEPT_UNOBSERVED)


def decode_noexcept_unobserved(snap: Any) -> None:
    """Restore ``Function.is_noexcept_fact`` ``NOT_COLLECTED`` for every
    listed function; the others keep the ``PRESENT`` fact their stored
    ``is_noexcept`` decodes to. A stored value that does not decode is
    refused: reading it as "all observed" is the false clean it records."""
    fact = read_extension_fact(snap, NOEXCEPT_UNOBSERVED)
    if fact.status is FactStatus.NOT_COLLECTED:
        return
    if fact.status is not FactStatus.PRESENT or fact.value is None:
        if _blocked_reason(snap, NOEXCEPT_UNOBSERVED.section) is not None:
            return
        raise SnapshotError(
            "snapshot's noexcept_unobserved extension fact is unreadable: "
            + "; ".join(str(d) for d in fact.diagnostics)
        )
    names = set(fact.value)
    for func in snap.declarations.functions:
        if func.mangled in names:
            # Both halves set together, so the bridged pair stays consistent.
            func.is_noexcept = False
            func.is_noexcept_fact = Fact.not_collected()


def _sync_final_member_functions(snap: Any) -> None:
    """Write ``Function.is_final`` of the virtual functions as
    :data:`FINAL_MEMBER_FUNCTIONS`, or drop it when none was read."""
    if _blocked_reason(snap, FINAL_MEMBER_FUNCTIONS.section) is not None:
        return
    funcs = list(getattr(snap.declarations, "functions", ()))
    if not any(f.is_final is not None for f in funcs):
        _drop_extension_fact(snap, FINAL_MEMBER_FUNCTIONS)
        return
    write_extension_fact(
        snap,
        FINAL_MEMBER_FUNCTIONS,
        {
            "final": [f.mangled for f in funcs if f.is_final],
            "unobserved": [
                f.mangled for f in funcs if f.is_virtual and f.is_final is None
            ],
        },
    )


def _apply_final_member_functions(snap: Any) -> None:
    """Restore ``Function.is_final`` on the virtual functions; a stored value
    that does not decode is refused (it would read as "nothing is final")."""
    fact = read_extension_fact(snap, FINAL_MEMBER_FUNCTIONS)
    if fact.status is FactStatus.NOT_COLLECTED:
        return
    if fact.status is not FactStatus.PRESENT or fact.value is None:
        if _blocked_reason(snap, FINAL_MEMBER_FUNCTIONS.section) is not None:
            return
        raise SnapshotError(
            "snapshot's final_member_functions extension fact is unreadable: "
            + "; ".join(str(d) for d in fact.diagnostics)
        )
    final = set(fact.value["final"])
    unobserved = set(fact.value["unobserved"])
    for func in snap.declarations.functions:
        if func.mangled in final:
            func.is_final = True
        elif func.is_virtual and func.mangled not in unobserved:
            func.is_final = False


def _sync_binary_purity(snap: Any) -> None:
    """Write ``AbiSnapshot.binary_purity`` as :data:`BINARY_PURITY`, or drop
    a stale one when no binary evidence is held."""
    if _blocked_reason(snap, BINARY_PURITY.section) is not None:
        return
    value = getattr(snap, "binary_purity", None)
    if isinstance(value, dict):
        write_extension_fact(snap, BINARY_PURITY, value)
    elif value is None:
        _drop_extension_fact(snap, BINARY_PURITY)


def _apply_binary_purity(snap: Any) -> None:
    """Restore ``AbiSnapshot.binary_purity``; a stored value that does not
    decode is refused, since reading it as "no evidence" would silently drop
    the purity a header dump proved."""
    fact = read_extension_fact(snap, BINARY_PURITY)
    if fact.status is FactStatus.NOT_COLLECTED:
        return
    if fact.status is FactStatus.PRESENT and fact.value is not None:
        snap.binary_purity = fact.value
        return
    if _blocked_reason(snap, BINARY_PURITY.section) is not None:
        return
    raise SnapshotError(
        "snapshot's binary_purity extension fact is unreadable: "
        + "; ".join(str(d) for d in fact.diagnostics)
    )


def _drop_extension_fact(snap: Any, fact: ExtensionFact[Any]) -> None:
    """Remove *fact* from *snap*'s carried extensions (a model field reset to
    ``None`` claims no value, so a stale stored one must not be re-saved).
    Other facts and their ``must_understand`` entries are left alone."""
    ext = extensions_of(snap)
    if ext is None:
        return
    extras = ext.header_extras.get(fact.section)
    if not extras:
        return
    stored = dict(extras.get(EXTENSIONS_KEY, {}))
    if stored.pop(fact.name, None) is None and fact.name not in extras.get(
        MUST_UNDERSTAND_KEY, ()
    ):
        return
    if stored:
        extras[EXTENSIONS_KEY] = stored
    else:
        extras.pop(EXTENSIONS_KEY, None)
    names = [n for n in extras.get(MUST_UNDERSTAND_KEY, ()) if n != fact.name]
    if names:
        extras[MUST_UNDERSTAND_KEY] = names
    else:
        extras.pop(MUST_UNDERSTAND_KEY, None)
    ext.document_must_understand = [
        n for n in ext.document_must_understand if n != fact.name
    ]
    if not extras:
        ext.header_extras.pop(fact.section, None)


def apply_model_extension_facts(snap: Any) -> None:
    """The inverse of :func:`sync_model_extension_facts` on load. A missing
    or blocked concept scan leaves the field ``None`` (no scan), which names
    no gap -- what every older snapshot reads as. A stored value that does
    not decode is refused rather than read as that no-gap answer."""
    _apply_bitfield_units(snap)
    apply_export_read_fact(snap)
    apply_macho_sizes_fact(snap)
    elf = _platform_blocks(snap).get("elf")
    if elf is not None and _blocked_reason(snap, ELF_RTTI_ACCESS.section) is None:
        access = read_extension_fact(snap, ELF_RTTI_ACCESS)
        if access.status is FactStatus.PRESENT:
            elf.rtti_access = access.value
        elif access.status is not FactStatus.NOT_COLLECTED:
            raise SnapshotError(
                "snapshot's elf_rtti_access extension fact is unreadable"
            )
    apply_vtt_entries_fact(snap)
    _apply_binary_sha256(snap)
    _apply_concept_constraints(snap)
    if _blocked_reason(snap, PLAIN_CHAR_ENCODINGS.section) is None:
        encodings = read_extension_fact(snap, PLAIN_CHAR_ENCODINGS)
        if encodings.is_present and encodings.value is not None:
            advanced = snap.declarations.debug_advanced
            if advanced is None:
                raise SnapshotError(
                    "plain_char_encodings requires advanced DWARF metadata"
                )
            advanced.plain_char_encodings = set(encodings.value)
        elif encodings.status is not FactStatus.NOT_COLLECTED:
            raise SnapshotError(
                "snapshot's plain_char_encodings extension fact is unreadable"
            )
    _apply_stack_protector_census(snap)
    _apply_template_defaults(snap)
    decode_noexcept_unobserved(snap)
    _apply_final_member_functions(snap)
    traits = read_extension_fact(snap, RECORD_CALL_TRAITS)
    if traits.is_present and traits.value is not None:
        for record in snap.declarations.types:
            record.trivial_for_calls = traits.value.get(
                record.qualified_name or record.name
            )
    elif (
        traits.status == FactStatus.FAILED
        and _blocked_reason(snap, RECORD_CALL_TRAITS.section) is None
    ):
        raise SnapshotError("unreadable record call traits: " + str(traits.diagnostics))
    _apply_binary_purity(snap)
    _apply_typedef_origins(snap)
    _apply_std_reexports(snap)
    scan = read_extension_fact(snap, CXX_CONCEPT_HEADER_SCAN)
    if scan.status is FactStatus.PRESENT and isinstance(scan.value, bool):
        snap.cxx_concept_header_scan = scan.value
        return
    if scan.status is FactStatus.NOT_COLLECTED:
        return
    if _blocked_reason(snap, CXX_CONCEPT_HEADER_SCAN.section) is not None:
        return
    # A stored value that does not decode would read as "no scan" -- the
    # same no-gap answer as a clean run. Refuse it, as for export_read.
    raise SnapshotError(
        "snapshot's cxx_concept_header_scan extension fact is unreadable: "
        + "; ".join(str(d) for d in scan.diagnostics)
    )


def _apply_concept_constraints(snap: Any) -> None:
    """Restore ``cxx_concept_constraints``. Missing or blocked leaves it
    ``None`` (not modelled: the gap stays named); a stored value that does not
    decode is refused rather than read as "not modelled"."""
    table = read_extension_fact(snap, CXX_CONCEPT_CONSTRAINTS)
    if table.status is FactStatus.PRESENT and isinstance(table.value, dict):
        snap.cxx_concept_constraints = table.value
        return
    if table.status is FactStatus.NOT_COLLECTED:
        return
    if _blocked_reason(snap, CXX_CONCEPT_CONSTRAINTS.section) is not None:
        return
    raise SnapshotError(
        "snapshot's cxx_concept_constraints extension fact is unreadable: "
        + "; ".join(str(d) for d in table.diagnostics)
    )


def _apply_stack_protector_census(snap: Any) -> None:
    """Restore ``cu_stack_protector``. Missing or blocked leaves it ``None``
    (no unit read: a lost canary's cause stays unknown); a stored value that
    does not decode is refused rather than read as that unknown."""
    census = read_extension_fact(snap, CU_STACK_PROTECTOR)
    if census.status is FactStatus.PRESENT and isinstance(census.value, dict):
        snap.cu_stack_protector = census.value
        return
    if census.status is FactStatus.NOT_COLLECTED:
        return
    if _blocked_reason(snap, CU_STACK_PROTECTOR.section) is not None:
        return
    raise SnapshotError(
        "snapshot's cu_stack_protector extension fact is unreadable: "
        + "; ".join(str(d) for d in census.diagnostics)
    )


def _apply_template_defaults(snap: Any) -> None:
    """Restore ``cxx_template_defaults``. Missing or blocked leaves it ``None``
    (not modelled: the header-scan gap stays named); a stored value that does
    not decode is refused rather than read as "not modelled"."""
    table = read_extension_fact(snap, CXX_TEMPLATE_DEFAULTS)
    if table.status is FactStatus.PRESENT and isinstance(table.value, dict):
        snap.cxx_template_defaults = {
            key: None if row is None else tuple(row) for key, row in table.value.items()
        }
        return
    if table.status is FactStatus.NOT_COLLECTED:
        return
    if _blocked_reason(snap, CXX_TEMPLATE_DEFAULTS.section) is not None:
        return
    raise SnapshotError(
        "snapshot's cxx_template_defaults extension fact is unreadable: "
        + "; ".join(str(d) for d in table.diagnostics)
    )
