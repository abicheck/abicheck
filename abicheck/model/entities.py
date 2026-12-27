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

"""User-defined types: records (struct/class/union) and enumerations."""

from __future__ import annotations

from dataclasses import InitVar, dataclass, field
from typing import Any, NamedTuple, cast

from .abi_fundamental import AbiFundamental
from .extraction_scope import EntityOwnership
from .fact import (
    Fact,
    _Omitted,
    bridge_legacy_and_fact,
    resolved_fact_value,
    retire_bridge_fields,
)
from .identity import EntityId
from .native_record_layout import NativeRecordLayout
from .vocabulary import AccessLevel, ScopeOrigin

# ADR-063 Phase 0: private omission sentinels for RecordType's Fact[T]-backed
# fields — see model/fact.py's _Omitted/bridge_legacy_and_fact docstrings.
# cast() to the field's own real type so the declared type never widens;
# the list-typed sentinels are routed through a default_factory returning
# this same singleton (a *direct* mutable-typed dataclass default is
# rejected outright by `dataclasses`), never a fresh object per instance.
_OMITTED_BASES: list[str] = cast("list[str]", _Omitted())
_OMITTED_VIRTUAL_BASES: list[str] = cast("list[str]", _Omitted())
_OMITTED_VTABLE: list[str] = cast("list[str]", _Omitted())
_OMITTED_VPTR_OFFSET_BITS: int | None = cast("int | None", _Omitted())

# ADR-063 Phase 5 (eighth batch): TypeField's own case-(a) CV facts. `bool`
# has only two instances, so a bare False cannot double as an omission
# marker the way an empty list can — same shape as Param._OMITTED_IS_VA_LIST
# (model/declarations.py), and the same cast() so the declared field type
# never widens to `bool | None`.
_OMITTED_IS_CONST: bool = cast("bool", _Omitted())
_OMITTED_IS_VOLATILE: bool = cast("bool", _Omitted())
_OMITTED_IS_MUTABLE: bool = cast("bool", _Omitted())
# TypeField's other two case-(a) fields. Unlike every case-(b) field on
# RecordType/EnumType/Variable/Function, `None` here is a real, meaningful
# value ("this member has no default initializer" / "this member is not
# deprecated"), so it cannot double as the omission marker either -- the
# availability signal is the stale 'clang_field_initializer' fact family (model.snapshot_reliability)
# / clang_deprecation_facts_reliable, not the value.
_OMITTED_FIELD_DEFAULT: str | None = cast("str | None", _Omitted())
_OMITTED_FIELD_DEPRECATED: str | None = cast("str | None", _Omitted())
# ADR-063 Phase 5 (ninth batch): the same shape for RecordType's and
# EnumType's own `deprecated`.
_OMITTED_RECORD_DEPRECATED: str | None = cast("str | None", _Omitted())
_OMITTED_ENUM_DEPRECATED: str | None = cast("str | None", _Omitted())


@dataclass(slots=True)
class TypeField:
    name: str
    type: str
    offset_bits: int | None = None
    is_bitfield: bool = False
    bitfield_bits: int | None = None
    # ADR-063 Phase 5 (eighth batch): the three CV facts default to a private
    # omission sentinel (identity-compared in __post_init__), not a plain
    # False — an omitted field and an explicitly-confirmed-false one must
    # backfill their *_fact sibling differently (not_collected() vs.
    # present(False)). These are case-(a) fields: their availability is
    # carried by the stale 'header_cv' fact family (model.snapshot_reliability), not by their own
    # value, which is exactly why a bare False cannot answer "did anyone
    # look?" See is_const_fact/is_volatile_fact/is_mutable_fact below.
    is_const: bool = _OMITTED_IS_CONST
    is_volatile: bool = _OMITTED_IS_VOLATILE
    is_mutable: bool = _OMITTED_IS_MUTABLE
    access: AccessLevel = AccessLevel.PUBLIC
    # Default member initializer expression, verbatim (value not evaluated).
    # None = no initializer, or the dumper does not capture this (older
    # snapshots / non-castxml producers). As with Function.deprecated, None
    # is not unambiguously "unsupported" here — a real "gained/lost
    # initializer" transition has one side genuinely None by construction —
    # so the detector gates on header-tier confirmation at the *snapshot*
    # level (mirroring Param.default/param_defaults) rather than skipping
    # per-pair on either side being None.
    default: str | None = _OMITTED_FIELD_DEFAULT
    # See Function.deprecated for the message-string convention.
    deprecated: str | None = _OMITTED_FIELD_DEPRECATED
    # ADR-063 Phase 5 (eighth batch): Fact[bool] siblings for the three CV
    # facts above — a detector reads these, never the plain fields, once it
    # needs to tell "this producer never determined CV qualification"
    # (a DWARF/PDB record, or a pre-fix castxml snapshot whose blanket False
    # the stale 'header_cv' fact family (model.snapshot_reliability) already marks untrustworthy) apart
    # from a genuinely non-const field.
    is_const_fact: Fact[bool] | None = field(default=None, kw_only=True)
    is_volatile_fact: Fact[bool] | None = field(default=None, kw_only=True)
    is_mutable_fact: Fact[bool] | None = field(default=None, kw_only=True)
    default_fact: Fact[str | None] | None = field(default=None, kw_only=True)
    deprecated_fact: Fact[str | None] | None = field(default=None, kw_only=True)
    # See ``model.declarations.Param.type_identities_fact`` (schema v54).
    type_identities_fact: Fact[tuple[str, ...]] | None = field(
        default=None, kw_only=True, compare=False
    )
    # Schema v69: the ABI fact of this field's type -- see Param.type_abi_fact.
    type_abi_fact: Fact[AbiFundamental] | None = field(
        default=None, kw_only=True, compare=False
    )

    def __post_init__(self) -> None:
        self.is_const, self.is_const_fact = bridge_legacy_and_fact(
            self.is_const, self.is_const_fact, _OMITTED_IS_CONST, False
        )
        self.is_volatile, self.is_volatile_fact = bridge_legacy_and_fact(
            self.is_volatile, self.is_volatile_fact, _OMITTED_IS_VOLATILE, False
        )
        self.is_mutable, self.is_mutable_fact = bridge_legacy_and_fact(
            self.is_mutable, self.is_mutable_fact, _OMITTED_IS_MUTABLE, False
        )
        self.default, self.default_fact = bridge_legacy_and_fact(
            self.default, self.default_fact, _OMITTED_FIELD_DEFAULT, None
        )
        self.deprecated, self.deprecated_fact = bridge_legacy_and_fact(
            self.deprecated, self.deprecated_fact, _OMITTED_FIELD_DEPRECATED, None
        )


class DirectBase(NamedTuple):
    """A C++ direct base named by its record declaration."""

    identity: str
    virtual: bool
    access: str


class EmbeddedAggregateMember(NamedTuple):
    """A member of an unnamed record declared with a named field."""

    name: str
    type: str
    bitfield_bits: int | None


class EmbeddedAggregate(NamedTuple):
    """Declarator-owned aggregate whose members retain their own scope."""

    kind: str
    members: tuple[EmbeddedAggregateMember, ...]


@dataclass(slots=True)
class RecordType:
    """struct / class / union."""

    name: str
    kind: str  # "struct" | "class" | "union"
    size_bits: int | None = None
    alignment_bits: int | None = None
    fields: list[TypeField] = field(default_factory=list)
    # ADR-063 Phase 0: bases/virtual_bases/vtable default to a private
    # omission sentinel (identity-compared in __post_init__), not a plain
    # empty list — an omitted field and an explicitly-confirmed-empty one
    # must backfill their *_fact sibling differently (not_collected() vs.
    # present([])). See bases_fact/virtual_bases_fact/vtable_fact below.
    # ADR-063 Phase 10: constructor inputs only -- the *_fact siblings are the
    # one stored representation; after construction these names are read-only
    # views (model/fact.py's RetiredBridgeField).
    bases: InitVar[list[str]] = _OMITTED_BASES  # base class names
    virtual_bases: InitVar[list[str]] = _OMITTED_VIRTUAL_BASES
    vtable: InitVar[list[str]] = _OMITTED_VTABLE  # ordered vtable entries (mangled)
    source_location: str | None = None
    is_union: bool = False
    is_opaque: bool = (
        False  # incomplete type (forward-decl only; was complete → BREAKING)
    )
    # `final` class-key specifier. Tri-state to keep "unknown" distinct from
    # "not final":
    # - True  → declared `class C final { ... }` (castxml `final` attribute).
    # - False → declared without `final`.
    # - None  → dumper/loader could not determine (DWARF/symbols-only mode,
    #           which carries no `final` information; older snapshots). The
    #           diff skips the finality detector when either side is None to
    #           avoid false findings from schema evolution / tier downgrade.
    is_final: bool | None = None
    # True when this RecordType is a class/struct template's own pattern body
    # (e.g. the clang header backend's CXXRecordDecl nested inside a
    # ClassTemplateDecl) rather than a concrete, instantiable type. Its field
    # *names*/*types* are still real public surface, but it has no fixed
    # layout for any one instantiation — detectors that need real
    # size/offset data (e.g. DWARF layout backfill's name-based matching)
    # must not treat it as an ordinary type. Older CastXML and DWARF omit
    # uninstantiated patterns.
    is_template_pattern: bool = False
    # True when *every* entry in `fields` was flattened up from an anonymous
    # struct/union member by the clang header backend (clang emits an
    # IndirectFieldDecl for each such member; see dumper_clang.py) -- not
    # merely "at least one was" (Codex review): a mixed record like
    # `struct Foo { union { int i; }; int tag; };` has an ordinary field
    # (`tag`) with no such provenance guarantee, so the flag must be False
    # for it too. DWARF's own record builder (dwarf_snapshot.py) now flattens
    # *supported* anonymous aggregates too, but an unsupported producer/shape
    # or a cached snapshot predating that flatten still legitimately leaves
    # an all-anonymous record's DWARF view fieldless even though it carries
    # the real size_bits — a structural signal the DWARF layout backfill
    # needs to trust a
    # bare-suffix (namespaced) match for this case without also trusting an
    # ordinary record's coincidental match to an unrelated, fieldless type
    # reached the same way. False for every non-clang producer (castxml
    # computes real layout itself and is never backfilled; DWARF-only
    # snapshots have no header view to flatten).
    has_anonymous_aggregate_fields: bool = False
    # Provenance (ADR-015, schema v6) — see Function.source_header.
    source_header: str | None = None
    origin: ScopeOrigin = ScopeOrigin.UNKNOWN
    # ── Fine-grained layout descriptor (layout-closure work) ─────────────────
    # All tri-state / optional so "unknown" (DWARF-only or symbols-only dumps,
    # older snapshots) stays distinct from a real value; the layout detectors
    # skip a comparison whenever either side is None/empty, avoiding false
    # findings from schema evolution or an evidence-tier downgrade.
    #
    # Itanium "data size" (a.k.a. dsize/nvsize): the size occupied by the
    # object's own members *excluding* trailing tail padding. A derived class
    # may reuse a base's tail padding, so a change here can shift a derived
    # layout even when ``size_bits`` (the padded sizeof) is unchanged.
    data_size_bits: int | None = None
    # C++ type traits that govern tail-padding reuse and how the type is passed
    # by value (in registers vs. on the stack / via hidden reference).
    is_standard_layout: bool | None = None
    is_trivially_copyable: bool | None = None
    # The C++ ABI includes eligible copy/move constructors and the destructor.
    # Clang's trivial_abi attribute can override the ordinary classification.
    trivial_for_calls: bool | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )
    native_record_layout: NativeRecordLayout | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )
    # Namespace class templates granted access by this defined record.
    # None means the header backend did not establish the grant set.
    cxx_friend_templates: tuple[str, ...] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )
    # Compiler-confirmed direct aggregate members, in declaration order.
    # Optional declarations extension; absence leaves this contract unknown.
    cxx_designator_order: tuple[str, ...] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )
    # Fully resolved direct bases in declaration order. Paired readers can
    # compare their identities while older snapshots retain spelling facts.
    cxx_direct_bases_fact: Fact[tuple[DirectBase, ...]] = field(
        default_factory=Fact.not_collected, kw_only=True, metadata={"wire": False}
    )
    # Partial base patterns selected by an observed concrete instantiation, and
    # the base records of a concrete one whose written spelling omits defaults.
    # These edges support reachability without replacing the declared bases.
    instantiated_base_patterns: tuple[str, ...] | None = field(
        default=None, kw_only=True, compare=False, metadata={"wire": False}
    )
    # Exact linker names observed for accessible members of a concrete
    # public base selected by compiling the template's default arguments.
    witnessed_base_members: tuple[str, ...] | None = field(
        default=None, kw_only=True, compare=False, metadata={"wire": False}
    )
    embedded_aggregates: dict[str, EmbeddedAggregate] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )
    # Injected aggregates are indexed by member-name paths. A nested group
    # contributes its promoted fields to each ancestor's shape.
    anonymous_aggregates: dict[str, EmbeddedAggregate] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )
    # Bit offset of the vtable pointer within the object (0 for a simple
    # polymorphic class; nonzero with virtual bases). None when the type is
    # non-polymorphic or the dumper could not determine it. Introducing the
    # first virtual function makes this go from None → 0 and shifts every field.
    # ADR-063 Phase 0: defaults to a private omission sentinel, not the
    # literal `None` — `None` is already a real, meaningful value here
    # ("no vptr observed"), so `RecordType()` (omitted) and
    # `RecordType(vptr_offset_bits=None)` (explicit: confirmed no vptr)
    # must backfill vptr_offset_bits_fact differently. See __post_init__.
    vptr_offset_bits: InitVar[int | None] = _OMITTED_VPTR_OFFSET_BITS
    # Base-class subobject offsets: base name → bit offset within this object.
    # Distinct from ``bases`` (declaration order only): a base can *move* (e.g.
    # an empty-base-optimization is lost, or a member is inserted ahead of it)
    # without the name list reordering. Empty when unknown.
    base_offsets: dict[str, int] = field(default_factory=dict)
    # Namespace/enclosing-class-qualified spelling (e.g. "mylib::detail::Impl"),
    # set only when it differs from the bare ``name`` above. ``name`` itself
    # stays bare (matching the DWARF backend, which has no cheaper way to
    # qualify a struct name) so type-map lookups and DWARF/header merges keep
    # matching by the same key across both backends; this field exists solely
    # for namespace-aware checks (internal-leak detection, SYCL-queue param
    # matching) that need to see the real namespace path. None when the type
    # is at global scope or the dumper couldn't determine it (e.g. DWARF-only).
    qualified_name: str | None = None
    # Whether the class/struct declares at least one pure virtual function
    # (making it abstract — cannot be instantiated). Tri-state like
    # ``is_final``: True/False = captured (castxml's `abstract` attribute;
    # clang's `definitionData.isAbstract` since G31 Phase C); None =
    # dumper/loader could not determine (DWARF/symbols-only mode, older
    # snapshots). The diff skips comparison when either side is None.
    is_abstract: bool | None = None
    # See Function.deprecated for the message-string convention. ADR-063
    # Phase 5 (ninth batch): defaults to a private omission sentinel, since
    # `None` is a real value here ("not deprecated"), never an availability
    # signal -- the stale 'clang_deprecation' fact family (model.snapshot_reliability) carries that.
    deprecated: str | None = _OMITTED_RECORD_DEPRECATED

    # ── ADR-063 Phase 0: Fact[T] siblings for the fields AGENTS.md's
    # "Known gaps" names as actively causing fabricated findings from
    # absent evidence (type_vtable_changed, the accepted type_base_changed
    # gap). Default None means "caller supplied neither form" — distinct
    # from Fact.not_collected(), which is an explicit claim; __post_init__
    # backfills from whichever of the legacy field / Fact sibling the
    # caller actually supplied (see model/fact.py's bridge_legacy_and_fact).
    # A detector reads these, never the plain bases/virtual_bases/vtable/
    # vptr_offset_bits fields above, which stay for one release only for
    # asdict()-based external-consumer compatibility (kept in sync with
    # the Fact sibling at every construction site, never independently
    # assigned again after this phase).
    bases_fact: Fact[list[str]] | None = field(default=None, kw_only=True)
    virtual_bases_fact: Fact[list[str]] | None = field(default=None, kw_only=True)
    # Base-class access specifier per base name (direct and virtual), spelled
    # "public"/"protected"/"private". Keys are the same spellings as
    # bases/virtual_bases. Absent or NOT_COLLECTED means "unknown" (e.g. an
    # older snapshot, or DWARF which this slice does not read), never "public".
    base_access_fact: Fact[dict[str, str]] = field(
        default_factory=Fact.not_collected, kw_only=True
    )
    vtable_fact: Fact[list[str]] | None = field(default=None, kw_only=True)
    vptr_offset_bits_fact: Fact[int | None] | None = field(default=None, kw_only=True)

    # ── ADR-063 Phase 2 (third slice): the resolved identity carrier ────────
    # The plan's Phase 2 open design question ("option (a) a real carrier
    # field vs. option (b) defer every post-parse consumer to Phase 6") is
    # resolved as option (a): `EntityId` is computed ONCE, at parse time --
    # the only point the typed `ScopePath` exists at all -- and carried
    # forward here. See docs/contribute/plans/one-semantic-pipeline.md's
    # Phase 2 section for the full decision and its consequences.
    #
    # Four properties of this field are deliberate, not incidental:
    #
    # * `None` is a real, honest value: "no producer supplied one". Every
    #   external caller constructing a `RecordType` directly (this is a
    #   public API dataclass) gets `None` rather than a fabricated identity
    #   -- inventing one from the flattened `name`/`qualified_name` is
    #   exactly the structurally-insufficient reconstruction the plan found
    #   cannot work.
    # * `kw_only=True`, appended last: a public, non-keyword-only dataclass
    #   cannot take a positional insertion without silently rebinding an
    #   existing caller's arguments (the same reasoning
    #   `Function.hidden_friend_owner` already records).
    # * `compare=False`: identity is *derived* from the declaration, so
    #   folding it into `__eq__` would make two otherwise-identical model
    #   objects compare unequal purely on whether a producer wired it --
    #   the same identity-vs-payload discipline `identity.Record.access`
    #   already applies one level down.
    # * **Persisted (schema v28), but not yet readable.** `serialization.
    #   snapshot_to_dict`/`snapshot_from_dict` round-trip it through
    #   `storage/entity_id_codec.py`'s bridge onto `storage/entity_ids.py`'s
    #   `ScopePath`-preserving wire-schema-v2 `EntityId` encoding -- a
    #   reloaded snapshot's declarations carry the identical `entity_id` an
    #   in-memory one does (or `None`, honestly, when nothing resolved one).
    #   **No diff/report consumer may read this field yet regardless**: the
    #   `finding_identity.py` algorithm migration and the post-parse
    #   consumer migrations (ADR-063 Phase 2's remaining items) haven't
    #   landed, so nothing yet gives this field a defined meaning to a
    #   comparison -- reading it early would be acting on a value nothing
    #   has committed to the semantics of.
    entity_id: EntityId | None = field(default=None, kw_only=True, compare=False)
    # ADR-075 D2: owner/contract/rule id, stamped once by
    # ``extract.ownership_stamp``. ``None`` is *unclassified* (a pre-v52
    # snapshot, a hand-built declaration) -- read it through
    # ``model.extraction_scope.ownership_of``, never directly. Persisted as
    # an interned table (``storage/extraction_scope_codec.py``), not per entity.
    ownership_fact: Fact[EntityOwnership] | None = field(
        default=None, kw_only=True, compare=False, repr=False
    )

    # ADR-063 Phase 5 (D7's first registered conversion): Fact[bool | None]
    # sibling of is_final, appended last per this file's own "append new
    # fields at the end" convention (see model/AGENTS.md) rather than
    # grouped next to the other Fact[T] siblings above, which predate it.
    # Unlike bases/virtual_bases/vtable/vptr_offset_bits above, is_final
    # needs no private omission sentinel and no snapshot-level reliability
    # flag — its own None already unambiguously means "dumper/loader could
    # not determine" (there is no separate "confirmed no evidence" state
    # distinct from the field simply being unset), so __post_init__
    # bridges directly off the literal None.
    is_final_fact: Fact[bool | None] | None = field(default=None, kw_only=True)

    # ADR-063 Phase 5 (second registered batch): Fact[...] siblings for the
    # remaining RecordType case-(b) fields the plan's Scope section names —
    # every one of them already tri-state (`X | None`) at its own declared
    # type, with a documented backend/schema-dependence comment, and no
    # separate `*_facts_reliable` snapshot flag. Identical shape to
    # is_final_fact above: __post_init__ bridges directly off the literal
    # None (the field's own None already unambiguously means "dumper/loader
    # could not determine" — there is no separate "confirmed no evidence"
    # state distinct from the field simply being unset). Appended last, in
    # the same declaration order as the legacy fields they describe, per
    # this file's own "append new fields at the end" convention.
    is_abstract_fact: Fact[bool | None] | None = field(default=None, kw_only=True)
    data_size_bits_fact: Fact[int | None] | None = field(default=None, kw_only=True)
    is_standard_layout_fact: Fact[bool | None] | None = field(
        default=None, kw_only=True
    )
    is_trivially_copyable_fact: Fact[bool | None] | None = field(
        default=None, kw_only=True
    )
    qualified_name_fact: Fact[str | None] | None = field(default=None, kw_only=True)
    source_header_fact: Fact[str | None] | None = field(default=None, kw_only=True)
    # ADR-063 Phase 5 (ninth batch) -- case (a), see the field's own comment.
    deprecated_fact: Fact[str | None] | None = field(default=None, kw_only=True)
    # Schema v61, no legacy sibling: for a class-template specialization record
    # (``Box<double>``), PRESENT(True) when the header's own class-head declares
    # it (an explicit or partial specialization), PRESENT(False) when it was
    # instantiated from the primary template's declaration. castxml reads it
    # from the declaring header line (extract/headers/castxml/specialization.py);
    # any other producer, a non-specialization record, or a pre-v61 snapshot has
    # no PRESENT value. Only PRESENT(False) lets compare/template_instance_absence
    # treat a specialization the new header stops instantiating as not removed.
    specialization_declared_fact: Fact[bool] | None = field(
        default=None, kw_only=True, compare=False
    )
    # Schema v62, no legacy sibling: for a class-template pattern (the record
    # with ``is_template_pattern``), one entry per template parameter in
    # declaration order -- the spelled default argument, or ``None`` when that
    # parameter has no default. PRESENT only when a producer walked every
    # parameter of the pattern and spelled every default it found (type,
    # non-type and template-template parameters alike). CastXML never
    # records it (UNKNOWN); a pre-v62 snapshot has no PRESENT value. An
    # UNKNOWN side never compares equal to a recorded side (ADR-085 D1).
    template_param_defaults_fact: Fact[tuple[str | None, ...]] | None = field(
        default=None, kw_only=True, compare=False
    )

    def __post_init__(
        self,
        bases: list[str],
        virtual_bases: list[str],
        vtable: list[str],
        vptr_offset_bits: int | None,
    ) -> None:
        _, self.bases_fact = bridge_legacy_and_fact(
            bases, self.bases_fact, _OMITTED_BASES, []
        )
        _, self.virtual_bases_fact = bridge_legacy_and_fact(
            virtual_bases, self.virtual_bases_fact, _OMITTED_VIRTUAL_BASES, []
        )
        _, self.vtable_fact = bridge_legacy_and_fact(
            vtable, self.vtable_fact, _OMITTED_VTABLE, []
        )
        # base_access has no legacy plain-value sibling, so a pre-v26 document
        # (below the fact-decode threshold) hands in None. Coerce it to the
        # same NOT_COLLECTED the current-schema reader produces, so a save ->
        # load -> save is a fixed point (unknown in both, never a change).
        if self.base_access_fact is None:
            self.base_access_fact = Fact.not_collected()
        _, self.vptr_offset_bits_fact = bridge_legacy_and_fact(
            vptr_offset_bits,
            self.vptr_offset_bits_fact,
            _OMITTED_VPTR_OFFSET_BITS,
            None,
        )
        # `None` itself is the omission marker here — no private sentinel
        # needed, since a caller-supplied `is_final=None` and an omitted
        # `is_final` mean the identical thing (see the field's own comment).
        self.is_final, self.is_final_fact = bridge_legacy_and_fact(
            self.is_final, self.is_final_fact, None, None
        )
        self.is_abstract, self.is_abstract_fact = bridge_legacy_and_fact(
            self.is_abstract, self.is_abstract_fact, None, None
        )
        self.data_size_bits, self.data_size_bits_fact = bridge_legacy_and_fact(
            self.data_size_bits, self.data_size_bits_fact, None, None
        )
        self.is_standard_layout, self.is_standard_layout_fact = bridge_legacy_and_fact(
            self.is_standard_layout, self.is_standard_layout_fact, None, None
        )
        self.is_trivially_copyable, self.is_trivially_copyable_fact = (
            bridge_legacy_and_fact(
                self.is_trivially_copyable, self.is_trivially_copyable_fact, None, None
            )
        )
        self.qualified_name, self.qualified_name_fact = bridge_legacy_and_fact(
            self.qualified_name, self.qualified_name_fact, None, None
        )
        self.source_header, self.source_header_fact = bridge_legacy_and_fact(
            self.source_header, self.source_header_fact, None, None
        )
        self.deprecated, self.deprecated_fact = bridge_legacy_and_fact(
            self.deprecated, self.deprecated_fact, _OMITTED_RECORD_DEPRECATED, None
        )

    def resolved_bases(self) -> list[str]:
        """``bases_fact``, safely narrowed (ADR-063 Phase 0) -- a short,
        import-free alias for ``model.resolved_fact_value(self.bases_fact,
        [])`` wherever a caller already has a typed ``RecordType`` in hand.
        Exactly value-preserving; see that function's own docstring.
        """
        return resolved_fact_value(self.bases_fact, [])

    def resolved_virtual_bases(self) -> list[str]:
        """``virtual_bases_fact``, safely narrowed -- see
        :meth:`resolved_bases`.
        """
        return resolved_fact_value(self.virtual_bases_fact, [])

    def resolved_vtable(self) -> list[str]:
        """``vtable_fact``, safely narrowed -- see :meth:`resolved_bases`."""
        return resolved_fact_value(self.vtable_fact, [])

    def resolved_vptr_offset_bits(self) -> int | None:
        """``vptr_offset_bits_fact``, safely narrowed -- see
        :meth:`resolved_bases`."""
        return resolved_fact_value(self.vptr_offset_bits_fact, None)

    def vptr_pending(self, evidence: object) -> bool:
        """No vptr offset is resolved yet and *evidence* (a base list, the
        vtable, or ``True``) says one may exist -- DWARF's vptr fixed point."""
        return self.resolved_vptr_offset_bits() is None and bool(evidence)


retire_bridge_fields(
    RecordType,
    {"bases": [], "virtual_bases": [], "vtable": [], "vptr_offset_bits": None},
)


@dataclass(slots=True)
class EnumMember:
    name: str
    value: int


@dataclass(slots=True)
class EnumType:
    name: str
    members: list[EnumMember] = field(default_factory=list)
    underlying_type: str = "int"
    source_location: str | None = None
    # Provenance (ADR-015, schema v6) — see Function.source_header.
    source_header: str | None = None
    origin: ScopeOrigin = ScopeOrigin.UNKNOWN
    # `enum class` / `enum struct` (C++11 scoped enumeration) versus a plain
    # C-style enum. Tri-state like RecordType.is_final: True/False = captured
    # (castxml's `scoped` attribute); None = dumper/loader could not
    # determine (DWARF/symbols-only mode, older snapshots, non-castxml
    # header producers). The diff skips comparison when either side is None.
    is_scoped: bool | None = None
    # See Function.deprecated for the message-string convention. ADR-063
    # Phase 5 (ninth batch): defaults to a private omission sentinel, since
    # `None` is a real value here ("not deprecated"), never an availability
    # signal -- the stale 'clang_deprecation' fact family (model.snapshot_reliability) carries that.
    deprecated: str | None = _OMITTED_ENUM_DEPRECATED
    # Namespace/enclosing-class-qualified spelling, mirroring
    # ``RecordType.qualified_name`` (same bare-``name``-collision motivation:
    # PR #608 follow-up). ``name`` stays bare for the same DWARF-parity and
    # type-map-key reasons documented on ``RecordType.qualified_name``. None
    # when the enum is at global scope or the dumper couldn't determine it.
    qualified_name: str | None = None
    # ADR-063 Phase 2 identity carrier (persisted since schema v28) -- see
    # RecordType.entity_id above for the full rationale, including why this
    # is keyword-only, excluded from equality, and not yet readable by any
    # consumer.
    entity_id: EntityId | None = field(default=None, kw_only=True, compare=False)
    # ADR-075 D2: owner/contract/rule id, stamped once by
    # ``extract.ownership_stamp``. ``None`` is *unclassified* (a pre-v52
    # snapshot, a hand-built declaration) -- read it through
    # ``model.extraction_scope.ownership_of``, never directly. Persisted as
    # an interned table (``storage/extraction_scope_codec.py``), not per entity.
    ownership_fact: Fact[EntityOwnership] | None = field(
        default=None, kw_only=True, compare=False, repr=False
    )

    # ADR-063 Phase 5 (third batch): Fact[str | None] siblings for
    # EnumType's own case-(b) fields, mirroring RecordType.qualified_name_fact/
    # source_header_fact exactly (same fields, same rationale -- see those
    # fields' own comments in this file). __post_init__ bridges directly
    # off the literal None, the same "no separate confirmed-absence state"
    # pattern every other case-(b) field in this batch uses.
    qualified_name_fact: Fact[str | None] | None = field(default=None, kw_only=True)
    source_header_fact: Fact[str | None] | None = field(default=None, kw_only=True)
    # ADR-063 Phase 5 (ninth batch), both case (a) and both guarded by
    # the stale 'clang_deprecation' fact family (model.snapshot_reliability): `is_scoped` needs no
    # omission sentinel (its own None already means "not determined" --
    # castxml is its only real producer), `deprecated` does (None means
    # "not deprecated" there).
    deprecated_fact: Fact[str | None] | None = field(default=None, kw_only=True)
    is_scoped_fact: Fact[bool | None] | None = field(default=None, kw_only=True)
    # True when the producer read only a declaration (``enum class E : int;``)
    # and knows of no definition, so ``members`` is unknown rather than empty.
    # Persisted as ``abicheck.unlisted_enums``.
    enumerators_unseen: bool | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )

    def __post_init__(self) -> None:
        self.qualified_name, self.qualified_name_fact = bridge_legacy_and_fact(
            self.qualified_name, self.qualified_name_fact, None, None
        )
        self.source_header, self.source_header_fact = bridge_legacy_and_fact(
            self.source_header, self.source_header_fact, None, None
        )
        self.deprecated, self.deprecated_fact = bridge_legacy_and_fact(
            self.deprecated, self.deprecated_fact, _OMITTED_ENUM_DEPRECATED, None
        )
        self.is_scoped, self.is_scoped_fact = bridge_legacy_and_fact(
            self.is_scoped, self.is_scoped_fact, None, None
        )


def record_layout_facts(
    bases: list[str],
    virtual_bases: list[str],
    vtable: list[str],
    vptr_offset_bits: int | None,
) -> dict[str, Any]:
    """``Fact.present(...)`` for all four ``RecordType`` layout fields at once.

    ADR-063 Phase 0: a header-AST producer (castxml, direct-clang) that
    resolves these itself via real parse-time analysis states so
    explicitly, rather than leaving the omission bridge to infer
    ``Fact.present(...)`` from "a legacy value was supplied" — spread the
    result into the ``RecordType(...)`` call alongside the matching legacy
    keyword arguments, e.g. ``RecordType(bases=bases, vtable=vtable, ...,
    **record_layout_facts(bases, virtual_bases, vtable, vptr_offset_bits))``.
    Not used for DWARF's ``vptr_offset_bits``, which a post-construction
    fixed-point pass may still revise — see :func:`resolve_vptr_offset_bits`.
    """
    return {
        "bases_fact": Fact.present(bases),
        "virtual_bases_fact": Fact.present(virtual_bases),
        "vtable_fact": Fact.present(vtable),
        "vptr_offset_bits_fact": Fact.present(vptr_offset_bits),
    }


def resolve_vptr_offset_bits(rec: RecordType, value: int) -> None:
    """Set ``vptr_offset_bits`` AND its ``Fact[T]`` sibling together.

    ADR-063 Phase 0: a caller resolving a class's vptr offset *after* the
    ``RecordType`` was already constructed (a post-construction fixed-point
    pass, a DWARF-corroboration backfill) must update both representations
    together — ``__post_init__`` already backfilled ``vptr_offset_bits_fact``
    from the pre-resolution state (typically ``Fact.not_collected()``, since
    ``None`` is what put the record on such a pass's worklist in the first
    place), and leaving it stale while only the legacy scalar moves silently
    loses exactly the fact this bridge exists to make visible.
    """
    rec.vptr_offset_bits_fact = Fact.present(value)
