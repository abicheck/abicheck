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

"""ELF dynamic-section and symbol facts as data.

The dataclasses an ELF binary's dynamic section and symbol tables are read
*into*. Parsing them is ``abicheck.elf_metadata``'s job; this module holds no
parsing logic and imports nothing outside ``model/`` itself (ADR-063 Phase 5's
``.fact`` bridge is a sibling leaf module, not the extractor), so ``model``
can own the shape of an ELF fact without depending on the extractor that
fills it in (ADR-061 Phase 5 — "``*_metadata.py`` conflate a model dataclass
with its parser").
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, TypedDict

from .covariant_vbase import VbaseWords
from .execution_cache import memoized_property
from .export_read import ExportReadState
from .fact import Fact, bridge_legacy_and_fact
from .secondary_destructors import MethodVcalls, SlotPair

#: OS-ABI values that are interchangeable on Linux. The GNU toolchain stamps a
#: binary ELFOSABI_GNU/LINUX (3) instead of ELFOSABI_SYSV/NONE (0) as a side
#: effect of using any GNU extension (IFUNC, STB_GNU_UNIQUE, …), so a SYSV↔GNU
#: transition is benign and must not be flagged (it routinely rides along with a
#: compatible change like adding an ifunc). Genuinely different OS ABIs
#: (FreeBSD, Solaris, …) still report.
BENIGN_OSABI = frozenset(
    {
        "ELFOSABI_SYSV",
        "ELFOSABI_NONE",
        "ELFOSABI_GNU",
        "ELFOSABI_LINUX",
    }
)


class SyclSpecMemberDefault(TypedDict):
    """A scalar specialization default at its byte offset in the aggregate."""

    offset: int
    value: str


class SymbolBinding(StrEnum):
    GLOBAL = "global"
    WEAK = "weak"
    LOCAL = "local"
    UNIQUE = "unique"  # STB_GNU_UNIQUE — process-wide uniqueness, inhibits dlclose
    OTHER = "other"
    UNKNOWN = "unknown"  # Legacy snapshot export with no recorded st_bind


class SymbolType(StrEnum):
    FUNC = "func"
    OBJECT = "object"
    TLS = "tls"
    IFUNC = "ifunc"  # STT_GNU_IFUNC
    COMMON = "common"  # STT_COMMON
    NOTYPE = "notype"
    OTHER = "other"


class ElfVersionBinding(StrEnum):
    """Which ``.gnu.version`` node an exported symbol is bound to.

    ``version == ""`` alone cannot say this: a symbol bound to a versioned
    library's base definition (``VER_FLG_BASE``, index 1 -- the SONAME node
    every symbol present before the library adopted versioning stays on) and
    a symbol carrying no version at all both leave it empty.
    """

    #: Not recorded: a pre-v58 snapshot, a non-ELF producer, or a
    #: ``.gnu.version`` entry that could not be read or resolved.
    UNKNOWN = "unknown"
    #: No ``.gnu.version`` section, ``VER_NDX_LOCAL`` (0), or index 1 in a
    #: library that defines no base version.
    UNVERSIONED = "unversioned"
    #: Index 1 in a library whose ``.gnu.version_d`` carries the
    #: ``VER_FLG_BASE`` definition (``objdump -T`` prints ``Base``).
    BASE = "base"
    #: A named version node (``version`` holds its name).
    NAMED = "named"


@dataclass
class ElfSymbol:
    name: str
    binding: SymbolBinding = SymbolBinding.GLOBAL
    sym_type: SymbolType = SymbolType.FUNC
    size: int = 0
    version: str = ""  # version tag from .gnu.version_d/.gnu.version_r
    is_default: bool = True
    visibility: str = "default"  # default / hidden / protected / internal
    origin_lib: str | None = None  # Detected source library, None = native
    # Power-of-two address alignment derived from st_value (capped at the page
    # size, 4096). Segments load page-aligned, so alignment up to a page is
    # preserved at runtime. 0 = unknown (st_value 0, or a legacy snapshot).
    # Used to detect exported-data alignment reductions (copy-reloc hazard).
    value_alignment: int = 0
    # BLAKE2b-128 hex of a STT_FUNC symbol's code bytes
    # (extract/elf_code_hash.py). "" = not hashed (not a function, too small,
    # unreadable, or a pre-v56 snapshot). Equal hashes mean identical bytes;
    # unequal hashes are no evidence (PC-relative displacements move).
    code_hash: str = ""
    # What ``version == ""`` cannot say on its own (``ElfVersionBinding``).
    version_binding: ElfVersionBinding = ElfVersionBinding.UNKNOWN


@dataclass(frozen=True)
class VttEntryTarget:
    """The logical target of one Itanium VTT entry (``_ZTT``).

    A VTT entry is a pointer to an *address point*: a position inside a
    vtable or construction vtable. ``table`` is the symbol naming that table
    (``_ZTV1V``, a local ``_ZTC1D0_1L``, or an undefined imported vtable)
    and ``offset`` the byte distance from the table's start to the address
    point. Neither depends on where the linker placed the table, so a relink
    that moves it keeps the value; the relocation form (``R_X86_64_64``
    against a symbol, ``R_X86_64_RELATIVE``, ``DT_RELR``) is resolved away
    (``extract/elf_vtt_entries.py``).
    """

    table: str
    offset: int


@dataclass
class ElfImport:
    """An undefined (imported) dynamic symbol — what this DSO requires."""

    name: str
    binding: SymbolBinding = SymbolBinding.GLOBAL  # GLOBAL or WEAK
    sym_type: SymbolType = SymbolType.NOTYPE
    version: str = ""  # required version tag (from .gnu.version + .gnu.version_r)
    is_default: bool = True  # @@default vs @specific
    # Soname of the library that .gnu.version_r names as the provider of this
    # symbol's required version. GNU version labels are scoped per verneed
    # provider (not globally unique), so this disambiguates which DSO satisfies
    # the import when two providers share a label. "" when unversioned.
    version_soname: str = ""


@dataclass
class ElfMetadata:
    """ELF dynamic-section + symbol metadata for one .so.

    NOTE: Do NOT add ``frozen=True`` to this dataclass — ``@memoized_property``
    (used by ``symbol_map``) requires a writable instance ``__dict__``.
    """

    soname: str = ""
    needed: list[str] = field(default_factory=list)
    rpath: str = ""
    runpath: str = ""

    # Symbol versions defined by this library (.gnu.version_d)
    versions_defined: list[str] = field(default_factory=list)
    # Symbol versions required from other libraries (.gnu.version_r)
    # dict: library_soname → list of version strings
    versions_required: dict[str, list[str]] = field(default_factory=dict)

    # Exported symbols (.dynsym, GLOBAL/WEAK, not UND, not hidden/internal)
    symbols: list[ElfSymbol] = field(default_factory=list)

    # Imported symbols (.dynsym, SHN_UNDEF, GLOBAL/WEAK)
    imports: list[ElfImport] = field(default_factory=list)

    # ELF interpreter (PT_INTERP, e.g. /lib64/ld-linux-x86-64.so.2)
    interpreter: str = ""
    # ELF data encoding from EI_DATA: "LSB" (little) / "MSB" (big).
    # "" = not captured (legacy snapshot) — detectors must skip, not compare.
    ei_data: str = ""
    # Minimum kernel version from the NT_GNU_ABI_TAG note (.note.ABI-tag),
    # e.g. "3.2.0". "" = note absent or not captured.
    min_kernel_version: str = ""
    # dlopen/dlclose-contract flags decoded from DT_FLAGS/DT_FLAGS_1:
    # subset of {"NODELETE", "NOOPEN", "ORIGIN"}. None = not captured
    # (legacy snapshot); frozenset() = captured, none set.
    dynamic_flags: frozenset[str] | None = None
    # Load/unload-time code presence (DT_INIT/DT_INIT_ARRAY and
    # DT_FINI/DT_FINI_ARRAY). None = not captured (legacy snapshot).
    has_init: bool | None = None
    has_fini: bool | None = None

    # PT_GNU_STACK: True when the ELF has an executable stack (RWE flags).
    # This is a security bad practice (disables NX protection).
    has_executable_stack: bool = False

    # ── checksec-equivalent hardening surface ────────────────────────────
    # These mirror what `checksec`/`hardening-check` report so a release that
    # silently weakens a hardening property can be diffed (see G12).
    #
    # RELRO level: "none" | "partial" | "full".
    #   partial = PT_GNU_RELRO segment present (GOT moved to a read-only page
    #             after relocation), full = partial + BIND_NOW (eager binding,
    #             so the whole GOT is read-only).
    relro: str = "none"
    # BIND_NOW eager binding (DT_BIND_NOW, DF_BIND_NOW, or DF_1_NOW).
    bind_now: bool = False
    # Position-independent executable (ET_DYN + DF_1_PIE). Shared libraries are
    # always position-independent; this flags PIE *executables* specifically.
    is_pie: bool = False
    # Stack-smashing protector: references __stack_chk_fail / __stack_chk_guard.
    has_stack_canary: bool = False
    # _FORTIFY_SOURCE: references at least one fortified libc wrapper (*_chk).
    has_fortify_source: bool = False
    # W^X violation: a loadable segment is simultaneously writable + executable.
    has_writable_executable_segment: bool = False
    # DT_SYMBOLIC/DF_SYMBOLIC: the object resolves its own references against
    # its own definitions before the global scope (lookup-precedence change).
    is_symbolic: bool = False
    # DF_TEXTREL (DT_FLAGS) or the legacy DT_TEXTREL tag: the loader must write
    # into the text segment to apply relocations, defeating W^X / text-segment
    # sharing. Non-PIC code is the common cause.
    has_textrel: bool = False

    # Target pointer width in bytes (4 for ELFCLASS32, 8 for ELFCLASS64).
    # Used by diff_elf_layout.py to turn `_ZTV`/`_ZTI` object sizes into vtable
    # slot counts and inheritance shapes. Defaults to 8 (the common 64-bit case)
    # so in-memory snapshots constructed in tests need not set it explicitly.
    pointer_size: int = 8

    # ── ELF identity (G23-A3) ────────────────────────────────────────────
    # Header fields that define the binary's target contract. A drift here
    # means the two inputs are different-architecture / different-ABI images.
    # ``machine`` is the pyelftools e_machine string (e.g. "EM_X86_64");
    # ``elf_class`` is 32 or 64; ``osabi`` is the EI_OSABI string
    # (e.g. "ELFOSABI_SYSV"). ``e_flags`` is the raw per-arch flag word and
    # ``abi_flags`` a decoded, human-readable subset (float ABI / EABI version)
    # for the architectures we know how to decode (ARM, RISC-V, MIPS).
    machine: str = ""
    elf_class: int = 64
    osabi: str = ""
    e_flags: int = 0
    abi_flags: frozenset[str] = field(default_factory=frozenset)

    # ── Static-TLS drift (G23-A1) ────────────────────────────────────────
    # DF_STATIC_TLS in DT_FLAGS: the library uses the static (initial/local-exec)
    # TLS model and can no longer be reliably dlopen()ed. ``has_tls_symbols`` is
    # True when the library participates in TLS at all — set from *either* a
    # dynamic STT_TLS entry (defined OR an undefined `extern __thread` import) or
    # a PT_TLS program-header segment (which also covers hidden/local __thread
    # variables that never reach .dynsym). Both the import-only and hidden-local
    # cases are just as dlopen-hostile, so the DF_STATIC_TLS suppression guard
    # must consider all of them.
    has_static_tls: bool = False
    has_tls_symbols: bool = False

    # ── GNU-property hardening (G23-A2) ──────────────────────────────────
    # Control-flow protections carried in PT_GNU_PROPERTY / .note.gnu.property.
    # A set of feature tokens drawn from {"IBT", "SHSTK", "BTI", "PAC"}. Dropping
    # a feature between versions weakens the process-wide guarantee (a single
    # non-IBT/BTI DSO disables enforcement for the whole link map).
    gnu_properties: frozenset[str] = field(default_factory=frozenset)

    # ── Linker artifact facts (binutils & glibc skew) ────────────────────
    # DT_RELR packed relative relocations (`-z pack-relative-relocs`). A
    # DT_RELR binary needs glibc ≥ 2.36 (or an equivalent loader) — glibc
    # marks the requirement with a synthetic GLIBC_ABI_DT_RELR verneed.
    has_dt_relr: bool = False
    # Symbol hash-table styles present: subset of {"sysv", "gnu"}
    # (.hash → "sysv", .gnu.hash → "gnu"; ld --hash-style). Dropping a style
    # drops loaders/tools that only support that style.
    hash_styles: frozenset[str] = field(default_factory=frozenset)

    # Named direct bases whose VMI public flag could be read. Missing edges are unknown.
    rtti_access: dict[str, dict[str, bool]] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )
    # Byte offsets of the same bases. A virtual base has no entry, because its
    # descriptor names a vtable slot. None is unknown, never offset 0.
    rtti_base_offsets: dict[str, dict[str, int]] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    # RTTI -> direct virtual base RTTI -> (lookup distance, word offset, adjustment).
    rtti_virtual_base_words: VbaseWords | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )
    # Verified local primary vtable sizes for the result-word evidence above.
    rtti_local_vtable_sizes: dict[str, int] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    # Direct virtual base -> position corroborated by its secondary table's method.
    rtti_verified_virtual_base_offsets: dict[str, dict[str, int]] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    # ── Itanium VTT entry targets ────────────────────────────────────────
    # ``{_ZTT symbol: one target per pointer-sized entry}``, read from the
    # dynamic relocations (extract/elf_vtt_entries.py). Includes exported
    # VTTs and local VTTs with an exported primary vtable. An entry is
    # None when its target could not be resolved (no covering symbol, e.g.
    # a stripped .symtab, or an unsupported relocation). The whole map is
    # None when it is unavailable: the extension fact is absent (an older
    # writer), the image is not x86-64 ELF, or the read failed -- unknown,
    # never "no VTT entries".
    # Persisted as the binary section's ``abicheck.elf_vtt_entries`` extension
    # fact (ADR-062 D19), never as a block key.
    vtt_entries: dict[str, tuple[VttEntryTarget | None, ...]] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )
    # Exported vtable -> secondary adjustment magnitude -> (byte offset, D1, D0).
    secondary_destructor_slots: dict[str, dict[str, SlotPair]] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    # Secondary slot -> verified entry effect: plain adjustment thunk or digit:accessor.
    secondary_destructor_prefixes: dict[str, dict[str, str]] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    # Exported vtable -> byte offset of vcall word (decimal) -> signed adjustment.
    secondary_destructor_vcalls: dict[str, dict[str, int]] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    # Exported vtable -> slot byte offset (decimal) -> (thunk, address point, vcall value).
    secondary_method_vcalls: MethodVcalls | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    # Same slot shape, with covariant thunk names kept in a separate extension.
    secondary_covariant_vcalls: MethodVcalls | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    # Secondary vtable slot -> offset-to-top, for a verified direct receiver thunk.
    secondary_verified_vcall_tops: dict[str, dict[str, int]] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    # Secondary slot -> verified virtual return-adjustment lookup distance.
    secondary_verified_covariant_results: dict[str, dict[str, int]] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    # ADR-063 Phase 5 (seventh batch): Fact[...] siblings for this
    # dataclass's own schema-version-driven case-(b) fields -- the identical
    # "resting value can't distinguish not-captured from confirmed-empty"
    # shape as the four declaration dataclasses' own case-(b) fields, gated
    # by a persisted schema_version rather than a per-run backend choice.
    dynamic_flags_fact: Fact[frozenset[str] | None] | None = field(
        default=None, kw_only=True
    )
    has_init_fact: Fact[bool | None] | None = field(default=None, kw_only=True)
    has_fini_fact: Fact[bool | None] | None = field(default=None, kw_only=True)

    # ADR-079: how completely this block's export table was read --
    # model/export_read.py, persisted as the binary section's export_read
    # extension fact. ``UNRECORDED`` for a block no recording read produced
    # (and every document without the fact); never read as complete.
    # compare=False: a read outcome is provenance, not table content.
    export_read: ExportReadState = field(
        default=ExportReadState.UNRECORDED, compare=False, kw_only=True
    )

    sycl_images: list[dict[str, str]] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )
    sycl_global_linkage: list[dict[str, Any]] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )
    # One row per DPC++ device image: its kernel names and launch
    # requirements (extract/sycl_properties.py). ``None``: not read.
    sycl_kernel_requirements: list[dict[str, Any]] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    # An empty mapping marks the terminated-name property reader. A kernels
    # entry, when present, describes the indexed SPIR-V inventory (None when
    # incomplete). A missing fact identifies a legacy dump or no SYCL input.
    sycl_entry_points: dict[str, list[str] | None] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    # Non-weak version requirements read from .gnu.version_r. The dependency
    # walker persists the results of checking these against resolved providers.
    strong_version_needs: set[tuple[str, str]] = field(
        default_factory=set,
        kw_only=True,
        compare=False,
        metadata={"wire": False, "capture_only": True},
    )

    # GNU Vernaux's hidden bit governs unversioned fallbacks at load time.
    # It is separate from the matching dynamic symbol's VERSYM bit.
    version_need_hidden: dict[tuple[str, str], bool] = field(
        default_factory=dict,
        kw_only=True,
        compare=False,
        metadata={"wire": False, "capture_only": True},
    )

    # Byte displacement in a complete x86-64 load-to-EAX and return body,
    # keyed by unique unversioned export. This says nothing about the source
    # expression or layout by itself. Missing keys carry no evidence.
    rdi_load32_offsets: dict[str, int] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    # Proven return-state violation mask per unversioned export. Zero means
    # preserved in the modeled body. An absent key is unknown.
    sysv_return_states: dict[str, int] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    # Unversioned public objects sharing one address in this ELF. The group
    # contains only names, so relocating a complete group preserves the fact.
    # None means no dynamic storage observation was captured.
    object_alias_groups: tuple[tuple[str, ...], ...] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    # Groups containing a public weak definition, with any strong peers.
    # Older snapshots never observed weak aliases.
    weak_object_alias_groups: tuple[tuple[str, ...], ...] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    # Groups keyed by the exact loader name and version, regardless of the
    # default selector. Absence means that only unversioned aliases may be known.
    versioned_object_alias_groups: tuple[tuple[str, ...], ...] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    # TLS offsets identify storage within each thread's instance of this DSO.
    tls_alias_groups: tuple[tuple[str, ...], ...] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    # Transient indexes into symbols. Resolved after GNU version correlation.
    _object_alias_ordinals: tuple[tuple[int, ...], ...] | None = field(
        default=None, init=False, compare=False, repr=False, metadata={"wire": False}
    )

    def __post_init__(self) -> None:
        self.dynamic_flags, self.dynamic_flags_fact = bridge_legacy_and_fact(
            self.dynamic_flags, self.dynamic_flags_fact, None, None
        )
        self.has_init, self.has_init_fact = bridge_legacy_and_fact(
            self.has_init, self.has_init_fact, None, None
        )
        self.has_fini, self.has_fini_fact = bridge_legacy_and_fact(
            self.has_fini, self.has_fini_fact, None, None
        )

    @memoized_property
    def symbol_map(self) -> dict[str, ElfSymbol]:
        """Name → ElfSymbol mapping (built once, cached on first access).

        One entry per bare name, last ``.dynsym`` entry wins. It hides
        symbol-versioned aliases (``foo@VER1`` and ``foo@@VER2`` share a name),
        so a reader that must see every alias uses :attr:`symbol_aliases`.

        Thread safety: benign race — both threads compute the same dict;
        the last write wins. Functionally correct for read-only use.
        """
        return {s.name: s for s in self.symbols}

    @memoized_property
    def symbol_aliases(self) -> dict[str, list[ElfSymbol]]:
        """Bare name → every ElfSymbol carrying it, in ``.dynsym`` order.

        Unlike :attr:`symbol_map`, keeps each symbol-versioned alias. Built
        once and cached like :attr:`symbol_map`.
        """
        out: dict[str, list[ElfSymbol]] = {}
        for s in self.symbols:
            out.setdefault(s.name, []).append(s)
        return out

    def unambiguous_symbol(self, name: str) -> ElfSymbol | None:
        """The symbol for *name* if every versioned alias agrees, else None.

        Binding and visibility are read from one symbol. When aliases of one
        bare name disagree, no single value is true of the name, so this
        returns None instead of the last alias's value. None also covers an
        absent name.
        """
        aliases = self.symbol_aliases.get(name)
        if not aliases or any(
            alias.binding is SymbolBinding.UNKNOWN for alias in aliases
        ):
            return None
        first = aliases[0]
        for alias in aliases[1:]:
            if alias.binding != first.binding or alias.visibility != first.visibility:
                return None
        return first
