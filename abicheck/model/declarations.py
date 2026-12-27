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

"""Declared entities: a function or variable and the parameters it takes."""

from __future__ import annotations

from dataclasses import InitVar, dataclass, field
from typing import cast

from .abi_fundamental import AbiFundamental
from .elf_facts import SymbolBinding
from .entities import EmbeddedAggregate
from .explicit_instantiation import ExplicitInstantiation
from .extraction_scope import EntityOwnership
from .fact import Fact, _Omitted, bridge_legacy_and_fact, retire_bridge_fields
from .identity import EntityId
from .member_kind import MemberKind
from .vocabulary import AccessLevel, ElfVisibility, ParamKind, ScopeOrigin, Visibility

# ADR-063 Phase 0: private omission sentinel for Param.is_va_list's Fact[T]
# sibling — see model/fact.py's _Omitted/bridge_legacy_and_fact docstrings.
# bool has only two instances, so a bare True/False cannot double as an
# omission marker the way an empty list can for a list-typed field; this
# sentinel is cast() to bool so the declared field type never widens to
# bool | None (which would be a breaking change to this public dataclass's
# type for every reader, not only the ones migrating to Fact[T]).
_OMITTED_IS_VA_LIST: bool = cast(bool, _Omitted())
# ADR-063 Phase 5 (tenth batch): Param.is_restrict's own omission sentinel --
# same shape as _OMITTED_IS_VA_LIST above (a bare False cannot double as an
# omission marker), guarded by the stale 'clang_restrict' fact family (model.snapshot_reliability).
_OMITTED_IS_RESTRICT: bool = cast(bool, _Omitted())
# ADR-063 Phase 5 (eleventh batch): Param.kind's own omission sentinel.
# ParamKind.VALUE is both this field's resting value and a real answer (a
# genuine by-value parameter), so -- exactly like AccessLevel.PUBLIC for
# Variable.access below -- a bare VALUE cannot mark "no producer ever
# determined this"; guarded by the stale 'param_kind' fact family (model.snapshot_reliability).
_OMITTED_PARAM_KIND: ParamKind = cast("ParamKind", _Omitted())
# ADR-063 Phase 5 (ninth batch): `Function.deprecated`/`Variable.deprecated`
# share the identical case-(a) shape -- `None` means "not deprecated" as
# much as "not captured" (see Function.deprecated's own comment below), so
# availability is carried by the stale 'clang_deprecation' fact family (model.snapshot_reliability),
# never by the value.
_OMITTED_FUNC_DEPRECATED: str | None = cast("str | None", _Omitted())
# ADR-063 Phase 5 (twelfth batch): Function.is_inline's own omission sentinel.
# False is both this field's resting value and a real answer (an ordinary
# external-linkage function), so a bare False cannot mark "no producer ever
# determined inline linkage"; guarded by the stale 'inline' fact family
# (model.snapshot_reliability), exactly as _OMITTED_IS_RESTRICT is for Param.
_OMITTED_FUNC_IS_INLINE: bool = cast(bool, _Omitted())
_OMITTED_VAR_DEPRECATED: str | None = cast("str | None", _Omitted())
# ADR-063 Phase 5 (tenth batch): Variable.access's own omission sentinel.
# AccessLevel.PUBLIC is both this field's resting value and a real answer,
# so -- exactly like a bare False -- it cannot mark "nobody looked";
# the stale 'castxml_var_access' fact family (model.snapshot_reliability) carries that instead.
_OMITTED_VAR_ACCESS: AccessLevel = cast("AccessLevel", _Omitted())


@dataclass(slots=True)
class Param:
    name: str
    type: str
    # ADR-063 Phase 5 (eleventh batch): private omission sentinel, not a
    # plain ParamKind.VALUE -- see kind_fact below and __post_init__. Every
    # existing direct-construction call site that passes a real `kind=`
    # value is unaffected (bridge_legacy_and_fact backfills Fact.present());
    # only a caller that omits it entirely now yields Fact.not_collected()
    # instead of a value indistinguishable from a genuine by-value param.
    kind: ParamKind = _OMITTED_PARAM_KIND
    default: str | None = None  # has default value (value not preserved)
    pointer_depth: int = 0  # nesting: T=0, T*=1, T**=2
    # ADR-063 Phase 5 (tenth batch): private omission sentinel, not a plain
    # False -- see is_restrict_fact below and __post_init__.
    is_restrict: bool = _OMITTED_IS_RESTRICT  # restrict-qualified pointer
    # ADR-063 Phase 0: defaults to a private omission sentinel, not False —
    # see is_va_list_fact below and __post_init__.
    # ADR-063 Phase 10: a constructor input only; is_va_list_fact is stored.
    is_va_list: InitVar[bool] = _OMITTED_IS_VA_LIST  # parameter is va_list
    # Fact[bool] sibling — see RecordType's identical bases_fact/vtable_fact
    # comment in model/entities.py for the full rationale. A detector reads
    # this, never the plain is_va_list field above.
    is_va_list_fact: Fact[bool] | None = field(default=None, kw_only=True)
    # Fact[bool] sibling of is_restrict -- case (a), see the field's comment.
    is_restrict_fact: Fact[bool] | None = field(default=None, kw_only=True)
    # Fact[ParamKind] sibling of kind -- case (a), see the field's comment
    # above. A detector reads this (via compare/fact_comparison.compare_facts),
    # never the plain kind field, whenever it needs to tell "confirmed
    # by-value" apart from "no producer ever determined this parameter's
    # indirection kind" (diff_symbols._params_differ).
    kind_fact: Fact[ParamKind] | None = field(default=None, kw_only=True)
    # Resolved type identities of this slot (schema v54): the exact qualified
    # names of the records/enums the header backend *resolved* ``type`` to,
    # through pointer/reference/cv/array/typedef layers. ``type`` itself is
    # the bare source spelling (``Cache *``), which cannot say *which*
    # ``Cache`` when ``ns1::Cache`` and ``ns2::Cache`` both exist; this is
    # the compiler's own answer, so ``policy/captured_type_identities`` can
    # enter the exact public-surface walk without guessing. A ``Fact`` with
    # no legacy sibling (like ``binary_exported_fact``): ``PRESENT(())`` is
    # "captured, the slot names no record/enum", distinct from ``None``/
    # ``NOT_COLLECTED`` (clang JSON, DWARF, a pre-v54 snapshot). Provenance,
    # not ABI content, hence ``compare=False``.
    type_identities_fact: Fact[tuple[str, ...]] | None = field(
        default=None, kw_only=True, compare=False
    )
    # Schema v69: the ABI fact of this slot's type when it is a fundamental
    # (or an enum, _Atomic or vector of one) -- see model/abi_fundamental.py.
    # Absent (None) for every other type, and for a producer that did not
    # record it; an absent fact never proves two slots equal.
    type_abi_fact: Fact[AbiFundamental] | None = field(
        default=None, kw_only=True, compare=False
    )

    # The compiler's C++ ABI decision for this by-value record argument.
    # True means eligible for ordinary value passing, independent of size.
    trivial_for_calls_fact: Fact[bool] | None = field(
        default=None, kw_only=True, compare=False
    )
    # Full parameter type when the frontend resolved a concrete pack-index
    # alias. The written spelling stays in type for consumers without this fact.
    resolved_pack_index_type: str | None = field(
        default=None, kw_only=True, compare=False, metadata={"wire": False}
    )
    # CastXML omits a callback's exception specification. A successful
    # Clang join establishes it and, for a member pointer, the ref-qualifier
    # in `type`, including observed absence.
    callback_noexcept_observed: bool = field(
        default=False, kw_only=True, compare=False, metadata={"wire": False}
    )
    # Exact desugared type of a parameter written as a callable pointer alias.
    resolved_callable_type: str | None = field(
        default=None, kw_only=True, compare=False, metadata={"wire": False}
    )
    # Compiler-resolved class of a member pointer, optionally reached through
    # one ordinary pointer or reference. Its subobject layout matters to the caller.
    member_pointer_owner: str | None = field(
        default=None, kw_only=True, compare=False, metadata={"wire": False}
    )
    resolved_member_pointer_reference: str | None = field(
        default=None, kw_only=True, compare=False, metadata={"wire": False}
    )
    # Exact by-value member-pointer type for a resolved data member or nested method.
    resolved_member_pointer_type: str | None = field(
        default=None, kw_only=True, compare=False, metadata={"wire": False}
    )

    def __post_init__(self, is_va_list: bool) -> None:
        _, self.is_va_list_fact = bridge_legacy_and_fact(
            is_va_list, self.is_va_list_fact, _OMITTED_IS_VA_LIST, False
        )
        self.is_restrict, self.is_restrict_fact = bridge_legacy_and_fact(
            self.is_restrict, self.is_restrict_fact, _OMITTED_IS_RESTRICT, False
        )
        self.kind, self.kind_fact = bridge_legacy_and_fact(
            self.kind, self.kind_fact, _OMITTED_PARAM_KIND, ParamKind.VALUE
        )


retire_bridge_fields(Param, {"is_va_list": False})


@dataclass(slots=True)
class Function:
    name: str  # demangled
    mangled: str  # mangled symbol name
    return_type: str
    params: list[Param] = field(default_factory=list)
    visibility: Visibility = Visibility.PUBLIC
    is_virtual: bool = False
    # Availability lives in is_noexcept_fact (below): NOT_COLLECTED when the
    # producer did not observe the exception specification -- a castxml run
    # whose clang join could not read a header that spells one, or a
    # pre-generation-46 castxml baseline (which stored a blanket False). A
    # constructor given is_noexcept=None records exactly that.
    is_noexcept: bool = False
    is_extern_c: bool = False
    vtable_index: int | None = None
    source_location: str | None = None  # "header.h:42"
    is_static: bool = False
    is_const: bool = False  # const qualifier on this
    is_volatile: bool = False  # volatile qualifier on this
    is_pure_virtual: bool = False
    is_deleted: bool = False  # = delete; previously callable → BREAKING
    deleted_from_dwarf: bool = False  # True when is_deleted was set via DW_AT_deleted
    # Inline linkage, explicit or implicit: the `inline` keyword/attribute, a
    # `constexpr`/`consteval` function, or a member defined (or `= default`ed)
    # in its class body. Both header backends agree on this
    # (`extract/headers/clang/inline_semantics.py`). It is a fact about the
    # DECLARATION's linkage, not about a definition existing (`inline int f();`
    # is True with no body) and not about what a consumer emitted.
    # ADR-063 Phase 5 (twelfth batch): private omission sentinel, not a plain
    # False -- see is_inline_fact below and __post_init__.
    is_inline: bool = _OMITTED_FUNC_IS_INLINE
    access: AccessLevel = AccessLevel.PUBLIC  # public/protected/private
    return_pointer_depth: int = 0  # T=0, T*=1, T**=2
    elf_visibility: ElfVisibility | None = None  # ELF st_other (populated from .dynsym)
    ref_qualifier: str = ""  # "" (none), "&" (lvalue), "&&" (rvalue)
    # explicit specifier on constructors / conversion operators (DW_AT_explicit /
    # castxml @explicit). Tri-state to keep "unknown" distinct from "implicit":
    # - True  → source has `explicit` (or `explicit(true)`)
    # - False → source does not have `explicit`
    # - None  → snapshot loader does not know (older snapshots, dumpers that
    #           don't capture this attribute). The diff must skip the
    #           detector when either side is None to avoid false API_BREAK
    #           findings from schema evolution.
    is_explicit: bool | None = None
    # Hidden-friend marker (in-class `friend` declaration, often inline).
    # Tri-state to keep "unknown" distinct from "not a friend":
    # - True  → declared as a friend inside some class body (castxml
    #           ``befriending`` attribute on the class points to this fn).
    # - False → not a friend declaration.
    # - None  → dumper/loader could not determine (older snapshots, DWARF-
    #           only path). Diff detectors skip when either side is None.
    is_hidden_friend: bool | None = None
    # Provenance (ADR-015, schema v6). source_header is the defining header
    # (source_location with the line/col stripped); origin classifies it
    # against the provided public-header set. Both are additive: missing on
    # older snapshots and default to None / UNKNOWN.
    source_header: str | None = None
    origin: ScopeOrigin = ScopeOrigin.UNKNOWN
    # C ellipsis (...) — variadic calls use a different convention on common
    # ABIs (%al on SysV x86-64, stack args on Apple AArch64). Tri-state:
    # None = dumper/loader does not know (older snapshots); diff skips then.
    is_variadic: bool | None = None
    # Semantic contract attributes (nonnull, noreturn, format, alloc_size,
    # malloc, returns_nonnull, warn_unused_result, sentinel, ...), normalized
    # spellings. None = not captured (older snapshots / dumpers without
    # attribute support); [] = captured, none present. Diff skips on None.
    contract_attributes: list[str] | None = None
    # Dynamic exception specification spelling ("throw()", "throw(int)", ...).
    # "" = captured, no dynamic spec; None = not captured. `noexcept` is NOT
    # folded in here — it keeps its dedicated is_noexcept field and kinds.
    exception_spec: str | None = None
    # `[[deprecated]]`/`[[deprecated("msg")]]` (or castxml's `deprecation`
    # attribute, which carries the same message text): a non-empty string is
    # the message, "" is a bare `[[deprecated]]` with no message. Unlike most
    # other tri-state fields here, None does NOT unambiguously mean
    # "unsupported" — castxml also reports None for a genuinely
    # non-deprecated declaration (there is no separate "deprecated with no
    # info" state to distinguish it from). So the diff detector gates on
    # header-tier confirmation at the *snapshot* level (mirroring
    # Param.default/param_defaults's own header-tier-only gate), not by
    # skipping a None on either side of a single pair — that would silently
    # miss every real "gained/lost deprecated" transition, since one side of
    # a real transition is always None (not-deprecated) by construction.
    # ADR-063 Phase 5 (ninth batch): private omission sentinel, see
    # deprecated_fact below and _OMITTED_FUNC_DEPRECATED above.
    deprecated: str | None = _OMITTED_FUNC_DEPRECATED
    # Explicit C++11 `override` specifier on a virtual method declaration.
    # Tri-state like is_explicit/is_hidden_friend: True/False = captured;
    # None = dumper/loader does not know (older snapshots, DWARF/symbols-only
    # mode, or a non-virtual/non-method declaration for which the specifier
    # is not applicable). Populated by both header backends since G31 Phase C
    # (castxml's own `attributes` regex; clang's `OverrideAttr` child node).
    is_override: bool | None = None
    # Qualified name of the class whose body declares this friend (the
    # `befriending` owner in castxml terms), e.g. "ns::Foo". None when the
    # function is not a hidden friend, or the owner could not be resolved
    # (older snapshots, DWARF-only path). Surface classification must key
    # demotion off the *owner's* origin (system/private/public header), not
    # just the friend function's own — a hidden friend can never produce an
    # exported symbol by construction, but that is only a reason to skip the
    # not-exported check, not a reason to skip the header-provenance check.
    # Appended after all pre-existing fields (rather than inserted next to
    # is_hidden_friend) so this additive field cannot shift the positional
    # slot of any field that came before it (Codex review: Function is a
    # public, non-keyword-only dataclass, so an insertion mid-list would
    # silently rebind existing positional-constructor arguments instead of
    # failing).
    hidden_friend_owner: str | None = None
    # ELF symbol *linkage* (st_info.bind — GLOBAL/WEAK/LOCAL/UNIQUE/OTHER),
    # populated from .dynsym the same way elf_visibility is (see
    # dumper_elf_symbols._populate_elf_visibility). A Mach-O export carries
    # the same fact (N_WEAK_DEF / the export trie's weak flag -> WEAK, any
    # other export -> GLOBAL; storage's stamp_macho_elf_binding) so the
    # field, and a binding: selector on it, is platform-neutral. None on
    # a PE image (its export directory carries no linkage flag), an older
    # snapshot predating this field, or a declaration with
    # no matching exported symbol (e.g. a public header-only inline that
    # never made it into the dynamic symbol table). Distinguishes a WEAK
    # COMDAT definition (e.g. an in-class-defined/`inline` member) from a
    # GLOBAL/STRONG export on an otherwise-identical FUNC_REMOVED finding,
    # which neither `visibility` nor `is_inline` alone can do — but this is
    # PROVIDER-SIDE evidence only, about the *library's own build*, not a
    # guarantee about consumers: a WEAK/COMDAT symbol does not by itself mean
    # every consumer already carries its own copy (a public `extern template`
    # declaration is the documented counterexample — the consumer TU
    # deliberately does *not* instantiate, while the library's own explicit
    # instantiation still emits a WEAK/COMDAT definition, so the consumer can
    # hold an undefined reference to a symbol this field still reports as
    # WEAK). See AGENTS.md's "Linkage-blind removal" entry for why a heavier
    # removal-severity *demotion* keyed off this same fact was attempted and
    # reverted for exactly this reason — this field only makes the fact
    # visible on the model and matchable by a suppression selector, it does
    # not itself change any verdict, and a suppression author must not treat
    # WEAK alone as sufficient justification (see Suppression.binding's own
    # docstring for the full caveat). Known gap, same as elf_visibility: a
    # symbol-versioned bare name with mixed bindings across versions (e.g. a GLOBAL
    # old-ABI @V1 and a WEAK default @@V2) collapses to whichever entry
    # elf.symbol_map's last-write-wins dict happens to keep — see AGENTS.md's
    # dedicated entry for this field.
    elf_binding: SymbolBinding | None = None
    # True when this declaration was never written by the user — a
    # compiler-synthesized implicit special member (default/copy/move
    # constructor, copy/move assignment operator, destructor) the language
    # generates automatically rather than a real declaration in the public
    # header. Tri-state like is_explicit/is_override:
    # - True  → confirmed compiler-generated (castxml's own `artificial="1"`
    #           XML attribute, present on every function-like element it
    #           emits, not just Constructor/Destructor).
    # - False → confirmed user-written (clang's AST walk skips a node
    #           entirely whenever it is `isImplicit`, before it ever
    #           becomes a Function at all — so every Function this backend
    #           produces is structurally guaranteed non-implicit).
    # - None  → dumper/loader does not know (older snapshots, DWARF-only
    #           path — DWARF has no equivalent marker for this).
    # Exists to close a real bug: castxml's compiler-synthesized implicit
    # special members (and a synthesized `operator=`, which castxml gives a
    # real-looking Itanium mangled name) were leaking into the L4
    # source-ABI extractor's "reachable declaration surface" as if they
    # were genuine public API — see
    # `buildsource.source_extractors.base.entity_from_function`'s own
    # `api_relevant` computation, and AGENTS.md's "PR C" known-gaps entry
    # for the full empirical account.
    is_compiler_generated: bool | None = None
    # The return type's resolved identities -- see
    # ``Param.type_identities_fact``.
    return_type_identities_fact: Fact[tuple[str, ...]] | None = field(
        default=None, kw_only=True, compare=False
    )
    # Schema v69: the ABI fact of the return type (see Param.type_abi_fact).
    return_type_abi_fact: Fact[AbiFundamental] | None = field(
        default=None, kw_only=True, compare=False
    )
    # Schema v70: whether the return type is a record (struct/class/union)
    # passed by value -- True for ``Rec``, ``const Rec``, a typedef to ``Rec``;
    # False for a pointer, a reference, or any fundamental/enum. Unset (or
    # UNKNOWN) when a producer cannot say; an undetermined side never yields a
    # return-convention finding. See compare/record_return_convention.py.
    return_by_value_fact: Fact[bool] | None = field(
        default=None, kw_only=True, compare=False
    )
    # ADR-085 D1 for a function template: the spelled default of each template
    # parameter of the ``FunctionTemplateDecl`` this declaration is the pattern
    # of, in declaration order (``None`` for a parameter with no default). Set
    # only on a function-template pattern by a producer that records it (clang);
    # see ``model/entities.py``'s ``RecordType.template_param_defaults_fact``.
    template_param_defaults_fact: Fact[tuple[str | None, ...]] | None = field(
        default=None, kw_only=True, compare=False
    )
    # How the header declared this instance: an explicit instantiation or
    # specialization, or ``ABSENT`` for an implicit one. Set only by a producer
    # that reads the declaration kind (clang, ``extract/headers/clang/
    # explicit_instantiation.py``); castxml leaves it unset (``NOT_CAPTURED``).
    # Read by ``compare/template_instance_absence.py``. Persisted since v65.
    explicit_instantiation_fact: Fact[ExplicitInstantiation] | None = field(
        default=None, kw_only=True, compare=False
    )
    # Free function, non-static/static member, constructor or destructor, read
    # from the declaration's AST kind by a header backend (model/member_kind.py).
    # Unset for a producer that does not read it (DWARF, an older snapshot).
    # Read by the call axis (compare/call_interface.py). Persisted as a fact_codec key (absent: not collected).
    member_kind_fact: Fact[MemberKind] | None = field(
        default=None, kw_only=True, compare=False
    )
    # ADR-063 Phase 2 identity carrier (persisted since schema v28) -- see
    # ``model/entities.py``'s ``RecordType.entity_id`` for the full
    # rationale, including why this is keyword-only, excluded from
    # equality, and not yet readable by any consumer.
    entity_id: EntityId | None = field(default=None, kw_only=True, compare=False)
    # ADR-075 D2: owner/contract/rule id, stamped once by
    # ``extract.ownership_stamp``. ``None`` is *unclassified* (a pre-v52
    # snapshot, a hand-built declaration) -- read it through
    # ``model.extraction_scope.ownership_of``, never directly. Persisted as
    # an interned table (``storage/extraction_scope_codec.py``), not per entity.
    ownership_fact: Fact[EntityOwnership] | None = field(
        default=None, kw_only=True, compare=False, repr=False
    )
    # ADR-063 Phase 5 (fifth batch): Fact[...] siblings for this dataclass's
    # own ten case-(b) fields, mirroring Variable's identical fields exactly
    # -- each field's own None already unambiguously means "not captured",
    # so the generic bridge applies directly with no explicit
    # Fact.present(...) construction needed.
    contract_attributes_fact: Fact[list[str] | None] | None = field(
        default=None, kw_only=True
    )
    is_explicit_fact: Fact[bool | None] | None = field(default=None, kw_only=True)
    is_hidden_friend_fact: Fact[bool | None] | None = field(default=None, kw_only=True)
    source_header_fact: Fact[str | None] | None = field(default=None, kw_only=True)
    is_variadic_fact: Fact[bool | None] | None = field(default=None, kw_only=True)
    exception_spec_fact: Fact[str | None] | None = field(default=None, kw_only=True)
    is_override_fact: Fact[bool | None] | None = field(default=None, kw_only=True)
    hidden_friend_owner_fact: Fact[str | None] | None = field(
        default=None, kw_only=True
    )
    elf_binding_fact: Fact[SymbolBinding | None] | None = field(
        default=None, kw_only=True
    )
    # ADR-063 Phase 5 (ninth batch) -- case (a), see the field's own comment.
    deprecated_fact: Fact[str | None] | None = field(default=None, kw_only=True)
    is_compiler_generated_fact: Fact[bool | None] | None = field(
        default=None, kw_only=True
    )
    # Fact[bool] sibling of is_inline -- case (a), see the field's comment.
    constexpr_function_fact: Fact[bool] | None = field(default=None, kw_only=True)
    is_inline_fact: Fact[bool] | None = field(default=None, kw_only=True)
    # Fact[bool] sibling of is_noexcept (schema v70): NOT_COLLECTED when the
    # exception specification was not observed; the detector declines then.
    # Not a record key: storage carries it as the abicheck.noexcept_unobserved
    # extension fact (storage/extension_facts.py).
    is_noexcept_fact: Fact[bool] | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )
    # The C++11 ``final`` virt-specifier on a member function: True/False
    # when a header backend read it, None when not known or not applicable
    # (a free function, a constructor, DWARF/symbols-only). Not a record key:
    # storage carries it as the abicheck.final_member_functions extension
    # fact (storage/extension_facts.py, ADR-062 D19).
    is_final: bool | None = field(default=None, kw_only=True, metadata={"wire": False})
    # What the header itself says of a function that ``is_extern_c``, when it
    # was read as C++: True for C linkage, False for C++ linkage (the C name is
    # then the library's, and a new C++ caller asks for another one). None when
    # read as C or not known. Not a record key: storage carries it as the
    # abicheck.declared_language_linkage extension fact.
    declared_extern_c: bool | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )
    # Named primary module and direct import visibility, independent of ELF
    # export. None means the producer did not establish module evidence.
    module_export: tuple[str, bool] | None = field(
        default=None, kw_only=True, compare=False, metadata={"wire": False}
    )
    # Concrete pack-index return type when the header frontend resolved it.
    resolved_pack_index_return: str | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )
    # The three facts ``Visibility`` conflated (see
    # ``model/surface_facts.py``, which owns every read of these): (a) a
    # header this run parsed declares this entity, (b) it belongs to the
    # promised public contract for this run's scope/contract selection,
    # (c) the artifact's export table carries a symbol for it. Each is
    # independent of the other two, and each keeps a real "unknown" —
    # ``None`` here means "no producer set this", which the accessors in
    # that module resolve against the legacy ``visibility`` value rather
    # than inventing a negative. Never read directly: a plain read cannot
    # tell a confirmed ``False`` from unestablished evidence, which is the
    # exact conflation this split exists to close.
    declared_in_headers_fact: Fact[bool] | None = field(default=None, kw_only=True)
    in_public_contract_fact: Fact[bool] | None = field(default=None, kw_only=True)
    binary_exported_fact: Fact[bool] | None = field(default=None, kw_only=True)

    def __post_init__(self) -> None:
        self.contract_attributes, self.contract_attributes_fact = (
            bridge_legacy_and_fact(
                self.contract_attributes, self.contract_attributes_fact, None, None
            )
        )
        self.is_explicit, self.is_explicit_fact = bridge_legacy_and_fact(
            self.is_explicit, self.is_explicit_fact, None, None
        )
        self.is_hidden_friend, self.is_hidden_friend_fact = bridge_legacy_and_fact(
            self.is_hidden_friend, self.is_hidden_friend_fact, None, None
        )
        self.source_header, self.source_header_fact = bridge_legacy_and_fact(
            self.source_header, self.source_header_fact, None, None
        )
        self.is_variadic, self.is_variadic_fact = bridge_legacy_and_fact(
            self.is_variadic, self.is_variadic_fact, None, None
        )
        self.exception_spec, self.exception_spec_fact = bridge_legacy_and_fact(
            self.exception_spec, self.exception_spec_fact, None, None
        )
        self.is_override, self.is_override_fact = bridge_legacy_and_fact(
            self.is_override, self.is_override_fact, None, None
        )
        self.hidden_friend_owner, self.hidden_friend_owner_fact = (
            bridge_legacy_and_fact(
                self.hidden_friend_owner, self.hidden_friend_owner_fact, None, None
            )
        )
        self.elf_binding, self.elf_binding_fact = bridge_legacy_and_fact(
            self.elf_binding, self.elf_binding_fact, None, None
        )
        self.deprecated, self.deprecated_fact = bridge_legacy_and_fact(
            self.deprecated, self.deprecated_fact, _OMITTED_FUNC_DEPRECATED, None
        )
        self.is_compiler_generated, self.is_compiler_generated_fact = (
            bridge_legacy_and_fact(
                self.is_compiler_generated,
                self.is_compiler_generated_fact,
                None,
                None,
            )
        )
        self.is_inline, self.is_inline_fact = bridge_legacy_and_fact(
            self.is_inline, self.is_inline_fact, _OMITTED_FUNC_IS_INLINE, False
        )
        # A legacy None (not observed) is this field's omission marker; the
        # resting default False stays a real answer, as it always was.
        self.is_noexcept, self.is_noexcept_fact = bridge_legacy_and_fact(
            self.is_noexcept, self.is_noexcept_fact, cast(bool, None), False
        )


@dataclass(slots=True)
class Variable:
    name: str
    mangled: str
    type: str
    visibility: Visibility = Visibility.PUBLIC
    source_location: str | None = None
    is_const: bool = False  # const-qualified type (write → SIGSEGV)
    value: str | None = None  # initial value (compile-time constant, if known)
    # ADR-063 Phase 5 (tenth batch): private omission sentinel, not a plain
    # AccessLevel.PUBLIC -- see access_fact below and __post_init__.
    access: AccessLevel = _OMITTED_VAR_ACCESS  # public/protected/private
    elf_visibility: ElfVisibility | None = None  # ELF st_other (populated from .dynsym)
    # Provenance (ADR-015, schema v6) — see Function.source_header.
    source_header: str | None = None
    origin: ScopeOrigin = ScopeOrigin.UNKNOWN
    # Declared alignment in bits: an explicit alignas / __attribute__((aligned))
    # override when present, else the variable's type's natural (computed)
    # alignment when a dumper can resolve it. None = not captured (older
    # snapshots / dumpers without support).
    alignment_bits: int | None = None
    # See Function.deprecated for the message-string convention, and
    # _OMITTED_VAR_DEPRECATED for ADR-063 Phase 5's sentinel rationale.
    deprecated: str | None = _OMITTED_VAR_DEPRECATED
    # See Function.elf_binding for the ELF-linkage rationale; same population
    # path (dumper_elf_symbols._populate_elf_visibility).
    elf_binding: SymbolBinding | None = None
    # Storage-linkage signal, mirroring Function.is_static exactly (same
    # castxml `static="1"` XML attribute / clang `storageClass ==
    # "static"` AST-node field, populated by each header-AST backend's own
    # `parse_variables()`). Closes a real gap `tu_merge._variable_key`'s own
    # docstring long documented as a "known, accepted limitation": a plain-C
    # (or `extern "C"`) file-scope `static` variable has no Itanium mangling
    # marker at all (its mangled spelling equals its bare name, identical to
    # an ordinary external variable's), so before this field existed there
    # was no signal to tell a same-named `static` and `extern` C variable
    # apart across translation units -- confirmed empirically (PR #1024
    # review, CodeRabbit) to actually collide: `tu_merge.merge_fragments`
    # silently folded both into one `Variable`, discarding one entirely, and
    # `extract.manifest_semantic_ir` collapsed them onto one `EntityId`
    # (only accidentally kept apart when their source locations happened to
    # differ, since that axis is independent of linkage). Appended after
    # every pre-existing field (never inserted mid-list) so this additive
    # field cannot shift the positional slot of any field that came before
    # it. Unlike `Function.is_static`/`hidden_friend_owner` (older plain
    # positional appends), this one is keyword-only (Codex review,
    # `model/AGENTS.md`'s "Append new fields at the end, keyword-only where
    # a default is needed") -- every real call site already passes it by
    # keyword, so this closes off a new positional dependency without
    # touching any of them.
    is_static: bool = field(default=False, kw_only=True)
    # Generation 82: the initializer bytes of an exported object, read from its
    # file-backed, non-writable ELF section (lowercase hex). ``None`` is *not
    # read* -- unknown, never "changed". A pointer in a writable section
    # (``.data.rel.ro``) is never recorded, so a relocation-only change is not
    # an initializer change. Compared only against the other side's bytes of
    # the same length; a header ``value`` is never compared against these.
    initializer_hex: str | None = field(default=None, kw_only=True)
    # Member declarations of a by-value unnamed aggregate. None means the
    # producer did not establish a shape for this variable.
    embedded_aggregate: EmbeddedAggregate | None = field(
        default=None, kw_only=True, metadata={"wire": False}
    )
    # See ``Function.explicit_instantiation_fact``: a static data member of an
    # explicitly instantiated class template, or a namespace-scope template
    # variable instance.
    explicit_instantiation_fact: Fact[ExplicitInstantiation] | None = field(
        default=None, kw_only=True, compare=False
    )
    # See ``Param.type_identities_fact``.
    type_identities_fact: Fact[tuple[str, ...]] | None = field(
        default=None, kw_only=True, compare=False
    )
    # Schema v69: the ABI fact of the variable's type -- see Param.type_abi_fact.
    type_abi_fact: Fact[AbiFundamental] | None = field(
        default=None, kw_only=True, compare=False
    )
    # ADR-063 Phase 2 identity carrier (persisted since schema v28) -- see
    # ``model/entities.py``'s ``RecordType.entity_id`` for the full
    # rationale, including why this is keyword-only, excluded from
    # equality, and not yet readable by any consumer.
    entity_id: EntityId | None = field(default=None, kw_only=True, compare=False)
    # ADR-075 D2: owner/contract/rule id, stamped once by
    # ``extract.ownership_stamp``. ``None`` is *unclassified* (a pre-v52
    # snapshot, a hand-built declaration) -- read it through
    # ``model.extraction_scope.ownership_of``, never directly. Persisted as
    # an interned table (``storage/extraction_scope_codec.py``), not per entity.
    ownership_fact: Fact[EntityOwnership] | None = field(
        default=None, kw_only=True, compare=False, repr=False
    )
    # ADR-063 Phase 5 (fourth batch): Fact[...] siblings for this dataclass's
    # own case-(b) fields, mirroring RecordType.source_header_fact/
    # EnumType.source_header_fact exactly — each field's own None already
    # unambiguously means "not captured", so the generic bridge applies
    # directly with no explicit Fact.present(...) construction needed
    # (unlike qualified_name_fact on the other two dataclasses).
    source_header_fact: Fact[str | None] | None = field(default=None, kw_only=True)
    alignment_bits_fact: Fact[int | None] | None = field(default=None, kw_only=True)
    # ADR-063 Phase 5 (ninth batch) -- case (a), see the field's own comment.
    deprecated_fact: Fact[str | None] | None = field(default=None, kw_only=True)
    # ADR-063 Phase 5 (tenth batch) -- case (a), see the field's own comment.
    access_fact: Fact[AccessLevel] | None = field(default=None, kw_only=True)
    elf_binding_fact: Fact[SymbolBinding | None] | None = field(
        default=None, kw_only=True
    )
    # The three facts ``Visibility`` conflated (see
    # ``model/surface_facts.py``, which owns every read of these): (a) a
    # header this run parsed declares this entity, (b) it belongs to the
    # promised public contract for this run's scope/contract selection,
    # (c) the artifact's export table carries a symbol for it. Each is
    # independent of the other two, and each keeps a real "unknown" —
    # ``None`` here means "no producer set this", which the accessors in
    # that module resolve against the legacy ``visibility`` value rather
    # than inventing a negative. Never read directly: a plain read cannot
    # tell a confirmed ``False`` from unestablished evidence, which is the
    # exact conflation this split exists to close.
    declared_in_headers_fact: Fact[bool] | None = field(default=None, kw_only=True)
    in_public_contract_fact: Fact[bool] | None = field(default=None, kw_only=True)
    binary_exported_fact: Fact[bool] | None = field(default=None, kw_only=True)

    def __post_init__(self) -> None:
        self.source_header, self.source_header_fact = bridge_legacy_and_fact(
            self.source_header, self.source_header_fact, None, None
        )
        self.alignment_bits, self.alignment_bits_fact = bridge_legacy_and_fact(
            self.alignment_bits, self.alignment_bits_fact, None, None
        )
        self.elf_binding, self.elf_binding_fact = bridge_legacy_and_fact(
            self.elf_binding, self.elf_binding_fact, None, None
        )
        self.deprecated, self.deprecated_fact = bridge_legacy_and_fact(
            self.deprecated, self.deprecated_fact, _OMITTED_VAR_DEPRECATED, None
        )
        self.access, self.access_fact = bridge_legacy_and_fact(
            self.access, self.access_fact, _OMITTED_VAR_ACCESS, AccessLevel.PUBLIC
        )
