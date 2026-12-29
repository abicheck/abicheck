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

"""DWARF debug-information facts as data.

The record/enum layout dataclasses ``abicheck.dwarf_metadata`` produces and the
toolchain/advanced facts ``abicheck.dwarf_advanced`` produces. Both parsers
fill these in; neither shape depends on either parser (ADR-061 Phase 5)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from .abi_fundamental import AbiFundamental
from .fact import Fact
from .producer_switches import producer_words


@dataclass
class FieldInfo:
    """One field (member) inside a struct/union/class."""

    name: str
    type_name: str  # human-readable type (e.g. "int", "MyStruct *")
    # DW_AT_data_member_location. ``None`` = unknown (the location is absent
    # from a snapshot that does not carry it, or is unevaluable). Never 0 for
    # unknown: 0 is a real offset (union members). A consumer compares offsets
    # only when both sides are known (formal/lean/AbiLean/FieldOffset.lean).
    byte_offset: int | None
    # Size of the field's type. ``None`` = unknown (no evaluable DW_AT_byte_size
    # for the member's type). Never 0 for unknown: 0 is a real size (a flexible
    # array member, a zero-size aggregate). A consumer compares sizes only when
    # both sides are known.
    byte_size: int | None
    bit_offset: int = 0  # for bitfields: normalised bit offset from LSB
    bit_size: int = 0  # for bitfields: width in bits (0 = not a bitfield)
    # Schema v69: the ABI fact of the member's type (model/abi_fundamental.py),
    # read from the member DIE by extract/dwarf_abi_fact.py -- the same fact a
    # binary-only dump's TypeField carries. ``None`` when DWARF states no
    # fundamental for the type (a pointer, a struct), and on a pre-v69 load.
    type_abi_fact: AbiFundamental | None = None

    # Explicit DW_AT_byte_size of a legacy bit-field storage unit when it
    # differs from the referenced type. Persisted via the ADR-062 extension.
    legacy_unit_bytes: int | None = None
    # A direct nominal type's identity, including its DWARF lexical parents.
    qualified_type_name: str | None = field(default=None, kw_only=True)

    @property
    def is_vptr_member(self) -> bool:
        """Whether this is the compiler's artificial vptr member, not a data
        member. GCC names it ``_vptr.<Class>``, Clang ``_vptr$<Class>``
        (``extract.dwarf_records.local_vptr_member_offset_bits`` reads the
        same member with its ``DW_AT_artificial`` flag); this record does not
        keep the flag, and the separator cannot occur in a source identifier,
        so the producer's own spelling is the record of it."""
        return self.name.startswith(("_vptr.", "_vptr$"))


@dataclass
class StructLayout:
    """Size and field layout of a struct/class/union."""

    name: str
    byte_size: int  # DW_AT_byte_size
    alignment: int = 0  # DW_AT_alignment (DWARF 5; 0 = unknown)
    fields: list[FieldInfo] = field(default_factory=list)
    is_union: bool = False
    # Defining source header, when the debug info records it. DWARF leaves this
    # None (decl-file is resolved on the DIE path); the PDB pipeline fills it
    # from LF_UDT_SRC_LINE / LF_UDT_MOD_SRC_LINE so provenance (ADR-024 Phase 1)
    # works for Windows binaries.
    decl_file: str | None = None


@dataclass
class EnumInfo:
    """Enum type: underlying integer type + all named members."""

    name: str
    underlying_byte_size: int  # sizeof underlying integer type
    members: dict[str, int] = field(default_factory=dict)  # name → value
    # Defining source header — see StructLayout.decl_file (ADR-024 Phase 1).
    decl_file: str | None = None


@dataclass(frozen=True, slots=True)
class DwarfParameterSignature:
    name: str
    type_name: str
    pointer_depth: int
    type_abi_fact: Fact[AbiFundamental] | None = None
    # Qualified layout key reached directly by the parameter DIE.
    record_by_value: str | None = None
    #: The type without its aliases (``AbiSnapshot.resolved_slot_types``), here
    #: only beside header declarations, whose own table that one is.
    resolved_type: str | None = None


@dataclass(frozen=True, slots=True)
class DwarfFunctionSignature:
    """Return and argument information read from an exported subprogram DIE."""

    name: str
    return_type: str
    return_pointer_depth: int
    params: tuple[DwarfParameterSignature, ...]
    is_variadic: bool | None
    is_virtual: bool
    return_type_abi_fact: Fact[AbiFundamental] | None = None
    resolved_return_type: str | None = None


@dataclass(frozen=True, slots=True)
class DwarfVariableSignature:
    """Type and alignment evidence from an exported variable's DIE."""

    name: str
    type_name: str
    is_const: bool
    alignment_bits_fact: Fact[int | None] | None
    type_abi_fact: Fact[AbiFundamental] | None
    resolved_type: str | None = None


@dataclass
class DwarfMetadata:
    """All DWARF-derived ABI-relevant type information from one .so.

    BTF and CTF reduce to this shape through their ``to_dwarf_metadata()``.
    """

    # name → StructLayout  (structs, classes, unions)
    structs: dict[str, StructLayout] = field(default_factory=dict)
    # name → EnumInfo
    enums: dict[str, EnumInfo] = field(default_factory=dict)
    # DW_TAG_base_type name → DW_AT_byte_size. Captures scalar sizes whose ABI
    # can shift without any signature or mangling change — notably `long double`
    # under -mlong-double-64/-mabi=ibmlongdouble (G23 D2, same-mangling case).
    base_types: dict[str, int] = field(default_factory=dict)
    has_dwarf: bool = False  # False = binary had no DWARF info
    # ODR conflicts (evidence-entity-model Phase 2): further, *layout-distinct*
    # definitions of a name already in ``structs``/``enums`` -- another CU
    # defined it differently. ``structs``/``enums`` keep the first definition
    # (their long-standing behaviour); these keep the rest, so the debug-type
    # join can report the name as ambiguous instead of silently trusting the
    # first. An identical repeat is one type, not a conflict, and is not
    # recorded. Empty for a format that cannot observe one (BTF, illumos
    # CTF and PDB reduce to one definition per name before reaching this shape).
    struct_odr_conflicts: dict[str, list[StructLayout]] = field(default_factory=dict)
    enum_odr_conflicts: dict[str, list[EnumInfo]] = field(default_factory=dict)
    # Whether the producer looked for ODR conflicts at all. Only the DWARF
    # CU walk and the GNU CTF archive do; a converted BTF/illumos CTF/PDB shape and a snapshot stored
    # before schema v51 leave it False, so empty conflict maps there mean
    # "not looked for", never "none exist".
    odr_conflicts_observed: bool = False
    # None means that no independent callable inventory was captured.
    function_signatures: dict[str, DwarfFunctionSignature] | None = None
    variable_signatures: dict[str, DwarfVariableSignature] | None = None
    #: The typedefs that the two inventories name, and those these are made of.
    signature_typedefs: dict[str, str] | None = None


@dataclass
class ToolchainInfo:
    """Parsed DW_AT_producer metadata from a binary."""

    producer_string: str = ""  # raw DW_AT_producer value
    compiler: str = ""  # "GCC", "clang", "ICC" (ICC/ICX/DPC++ family)
    version: str = ""  # e.g. "13.2.1"
    abi_flags: set[str] = field(default_factory=set)  # extracted ABI-affecting flags
    vector_abi_flags: set[str] = field(
        default_factory=set
    )  # vector-function (SIMD clone) ABI flags
    wchar_flags: set[str] = field(
        default_factory=set
    )  # -fshort-wchar / -fno-short-wchar

    @property
    def records_switches(self) -> bool:
        """Whether the producer string carries the compiler's command-line switches.

        gcc appends them by default (``-grecord-gcc-switches``:
        ``"GNU C17 13.2.0 -mtune=generic -O2"``); clang, or gcc with
        ``-gno-record-gcc-switches``, records none, so an absent flag there
        says nothing about the build.
        """
        return any(w.startswith("-") for w in producer_words(self.producer_string))

    @property
    def switches_known(self) -> bool:
        """Whether an absent flag on this side means the build did not use it.

        False only on positive evidence of an unrecorded command line: a
        producer string with no switches and no flag parsed from anywhere
        (clang; gcc ``-gno-record-gcc-switches``; an MSVC producer label). A
        side with no producer string keeps the flags it was given.
        """
        return (
            self.records_switches
            or not self.producer_string
            or bool(self.abi_flags or self.vector_abi_flags or self.wchar_flags)
        )


class AdvancedExtractionStatus(StrEnum):
    """What the advanced DWARF extraction did, recorded by the extraction.

    ``NOT_RUN``: only a section-presence lookup was made; no payload was parsed.
    ``COMPLETED``: the parse ran to the end over the binary's DWARF. An empty
    payload is a real result, and ``has_dwarf`` says whether any DWARF was found.
    ``FAILED``: the extraction was invoked and errored; the payload is not usable.
    ``UNRECORDED``: nothing said. A hand-built object, or a snapshot decoded from
    a stored document, which carries no status. Readers fall back to the old
    inference for these.
    """

    NOT_RUN = "not_run"
    COMPLETED = "completed"
    FAILED = "failed"
    UNRECORDED = "unrecorded"


@dataclass
class AdvancedDwarfMetadata:
    """Sprint 4 metadata extracted from a single .so."""

    plain_char_encodings: set[int] = field(default_factory=set, kw_only=True)
    has_dwarf: bool = False
    # Normalized target architecture (_normalize_arch): "x86_64", "aarch64",
    # "i386", … Empty string when unknown (e.g. arch-less mock snapshots).
    # Gates the SysV-AMD64-specific aggregate-return-convention classification.
    target_arch: str = ""
    toolchain: ToolchainInfo = field(default_factory=ToolchainInfo)
    # linkage_name (mangled) → CC string for ALL externally-visible functions visited.
    # Storing "normal" explicitly lets the diff distinguish "became normal" from
    # "function was removed/added" (sparse dict would conflate the two cases).
    # NOTE: on Linux x86-64 this dict mostly contains "normal" entries since
    # DW_AT_calling_convention is rarely emitted by GCC/Clang for System V AMD64.
    calling_conventions: dict[str, str] = field(default_factory=dict)
    # linkage_name (mangled) → value ABI trait fingerprint derived from DWARF types.
    # Used as fallback signal when DW_AT_calling_convention is not emitted.
    # Example: "ret:v(trivial)" -> "ret:v(nontrivial)" can imply SysV ABI drift.
    value_abi_traits: dict[str, str] = field(default_factory=dict)
    # linkage_name (mangled) → where each by-value wide vector travels, as
    # "p0@vector:register|ret@vector:memory" (extract/dwarf_vector_passing.py).
    # Apart from the traits, which a reader without this fact compares whole;
    # stored as the debug section's ``abicheck.dwarf_vector_places`` extension.
    vector_places: dict[str, str] = field(default_factory=dict, kw_only=True)
    # C export → proven register of its first small by-value aggregate at entry.
    sysv_entry_carriers: dict[str, str] = field(default_factory=dict, kw_only=True)
    # linkage_name (mangled) → byte size of a by-value aggregate *return* type.
    # Used only to label a return triviality flip: a SysV AMD64 aggregate is
    # returned in registers only when it is trivial AND <= 16 bytes; a larger
    # struct is memory-returned regardless of triviality, so a triviality change
    # there is a value-ABI (copy-semantics) change, not a register<->sret flip.
    return_value_sizes: dict[str, int] = field(default_factory=dict)
    # linkage_name (mangled) → set membership when the by-value aggregate return
    # is forced to memory (sret) by an unaligned member (e.g. a packed struct).
    # Such a type is memory-returned regardless of size/triviality, so a
    # triviality flip there is never a register<->sret convention change.
    return_memory_classified: set[str] = field(default_factory=set)
    # struct names where any field has a misaligned byte offset → __attribute__((packed))
    packed_structs: set[str] = field(default_factory=set)
    # All struct/class names seen (for cross-referencing in diff to avoid
    # false "packing removed" when a struct was simply deleted)
    all_struct_names: set[str] = field(default_factory=set)
    # What the extraction did; see AdvancedExtractionStatus. Persisted as the
    # document's dwarf_advanced.extraction key since schema v68 (ADR-080), and
    # omitted while UNRECORDED, so a pre-v68 document decodes to UNRECORDED and
    # reads through the payload inference (docs/contribute/known-gaps/
    # advanced-facts-collected-infers-advanced-dwarf-extraction-ran.md).
    # compare=False: a status is provenance, not content, so equality must not
    # read a recorded status as a content difference.
    extraction: AdvancedExtractionStatus = field(
        default=AdvancedExtractionStatus.UNRECORDED, compare=False
    )


def debug_info_present(*metadata: DwarfMetadata | AdvancedDwarfMetadata | None) -> bool:
    """Whether any of *metadata* records debug info that was actually collected.

    The one supported way to ask "does this snapshot have L1 evidence?".
    ``bool(snap.dwarf)`` is **not** that question and never was: both metadata
    classes are plain dataclasses with no ``__bool__``, so an empty
    ``DwarfMetadata(has_dwarf=False)`` is truthy -- and every ELF dump attaches
    one unconditionally, including the symbols-only path that logs "no DWARF
    debug info" while doing so (``dumper_elf_fallback``,
    ``dwarf_presence.cheap_dwarf_presence_metadata``, which also returns that
    shape on *any* extraction exception). Object presence therefore proves
    nothing about content, and reading it as evidence reports a stripped binary
    as fully DWARF-covered.

    ``has_dwarf`` is the content flag, and it is already the signal BTF and CTF
    reduce to (``BtfMetadata.to_dwarf_metadata`` /
    ``CtfMetadata.to_dwarf_metadata`` set it), so this predicate counts those
    kernel debug formats as L1 evidence without naming them.

    This is a fact about what *was collected*, not about what a binary could
    have carried: a run that never attempted debug extraction answers ``False``
    here, which is "no evidence in hand", the reading AGENTS.md's "weaker
    evidence narrows conclusions" rule requires -- never a claim that the
    artifact is stripped.
    """
    return any(meta is not None and meta.has_dwarf for meta in metadata)


def advanced_facts_collected(meta: AdvancedDwarfMetadata | None) -> bool:
    """Whether *meta* carries advanced DWARF facts that were actually parsed.

    A strictly narrower question than :func:`debug_info_present`, because
    ``AdvancedDwarfMetadata.has_dwarf`` is overloaded: on the presence-only
    paths (``--depth binary``, ``symbols_only``) ``dwarf_presence`` sets it
    from a **section lookup** and deliberately parses none of the payload --
    that is the whole point of those paths, and several tests pin it. So the
    flag answers "the binary has debug info", which is what the L1 coverage
    row wants, and not "advanced facts are available", which is what a
    detector consuming those fields needs.

    When the extraction recorded its outcome (:class:`AdvancedExtractionStatus`),
    that status decides: a ``COMPLETED`` parse is collected even when its
    payload is empty, and ``NOT_RUN``/``FAILED`` are never collected, whatever
    the payload holds. Only ``UNRECORDED`` (a hand-built object, or a snapshot
    decoded from a stored document) falls back to inferring from the payload,
    which is the one case where an empty parse cannot be told from a parse that
    never ran.
    """
    if meta is None:
        return False
    status = meta.extraction
    if status is AdvancedExtractionStatus.COMPLETED:
        return meta.has_dwarf
    if status is not AdvancedExtractionStatus.UNRECORDED:
        return False
    if not meta.has_dwarf:
        return False
    # Every field `dwarf_advanced.diff_advanced_dwarf` reads, one per sub-diff:
    #   _diff_calling_conventions  -> calling_conventions
    #   _diff_value_abi_traits     -> value_abi_traits, vector_places,
    #                                 return_value_sizes,
    #                                 return_memory_classified
    #   _diff_struct_packing       -> packed_structs, all_struct_names
    #   _diff_toolchain_flags      -> toolchain.abi_flags
    #   _diff_vector_abi_flags     -> toolchain.vector_abi_flags
    #   _diff_wchar_flags          -> toolchain.wchar_flags
    # Omitting any of them turns this guard into a false negative: the whole
    # detector is skipped on both sides and real drift in the omitted family
    # goes unreported. The three `toolchain` flag sets were missed in the first
    # revision for exactly that reason (Codex review), so
    # `tests/test_debug_evidence_presence.py` now parametrizes over this list
    # rather than spot-checking one field.
    #
    # `producer_string` is not read by any sub-diff -- it is set on the
    # extraction path -- but it is still proof that advanced extraction ran, so
    # a snapshot carrying only it is "collected" rather than "never evaluated".
    # `target_arch` is the one non-findings discriminator, and it is what makes
    # this sound for a *successful but empty* parse: `dwarf_advanced` sets it
    # from the ELF header immediately after `has_dwarf=True`, while the
    # presence-only helpers leave it "". So a full parse of a CU with no
    # DW_AT_producer and no recognized functions or records -- every payload
    # field below empty -- is still distinguishable from "never parsed", and no
    # longer silently disables the detector on both sides (Codex review).
    #
    # Reached only for UNRECORDED. The recorded status is not persisted (see
    # ``AdvancedDwarfMetadata.extraction``), so every snapshot decoded from a
    # stored document still takes this path until the schema decision lands.
    if meta.target_arch:
        return True
    return bool(
        meta.calling_conventions
        or meta.value_abi_traits
        or meta.vector_places
        or meta.plain_char_encodings
        or meta.return_value_sizes
        or meta.return_memory_classified
        or meta.packed_structs
        or meta.all_struct_names
        or meta.toolchain.abi_flags
        or meta.toolchain.vector_abi_flags
        or meta.toolchain.wchar_flags
        or meta.toolchain.producer_string
    )
