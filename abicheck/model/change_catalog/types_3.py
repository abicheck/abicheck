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
"""ADR-093 WS-1: entries of ``types_1.py`` split out at the 800-line cap.

Whole entries moved unchanged from ``types_1.py`` (each gains only its
``observable_at``). Registered in ``types.py``.
"""

from __future__ import annotations

from .observability import (
    KindRelations,
    ObservabilityCondition,
    Platform,
    Subsumption,
    SubsumptionKey,
    observable,
)
from .registry import (
    ChangeEntity,
    ChangeKindMeta,
    ChangeOperation,
    ContractSubject,
    Verdict,
)

_B = Verdict.BREAKING
_C = Verdict.COMPATIBLE
_A = Verdict.API_BREAK
_R = Verdict.COMPATIBLE_WITH_RISK
_E = ChangeKindMeta
_ENT = ChangeEntity
_OP = ChangeOperation
_CS = ContractSubject

_OBS_B_ELF = observable(
    ("B",), condition=ObservabilityCondition(platform=frozenset({Platform.ELF}))
)
_OBS_H = observable(
    ("B", "H"), rationale="declaration-only fact: visible in the public header"
)
_OBS_DH = observable(
    ("B", "D"),
    ("B", "H"),
    rationale="layout or type fact: DWARF and the public header both carry it",
)

#: Record alignment is a layout fact the public header determines. DWARF
#: carries DW_AT_alignment only for explicitly aligned records. The members
#: give the alignment of the others, except of a packed one, so not every
#: alignment change is observable at {B,D}
#: (test_pack_rebuild_alignment_only_needs_the_header_dump, nightly #1992).
_OBS_ALIGN_H = observable(
    ("B", "H"),
    rationale="record alignment is a header layout fact; DWARF names no packed record",
)

TYPES_ENTRIES_3: list[ChangeKindMeta] = [
    _E(
        "type_alignment_changed",
        _B,
        impact="Misaligned access can cause bus errors on strict architectures or silent data corruption with SIMD.",
        description_template="Alignment changed: {name} ({old} → {new} bits)",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_ALIGN_H,),
    ),
    _E(
        "atomic_qualifier_changed",
        _B,
        impact="The `_Atomic` qualifier was added to or removed from a public "
        "field/param/return type. Per WG14 the size and alignment of an "
        "_Atomic-qualified type may differ from the unqualified type and "
        "varies across compilers, so layout and calling convention "
        "diverge and old code is miscompiled.",
        description_template="_Atomic {detail} on {name}: {old} → {new}. _Atomic size/alignment may differ from the unqualified type and varies across compilers.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        entity_from_field="entity_discriminator",
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "base_class_offset_changed",
        _B,
        impact="A base-class subobject moved to a different offset within the derived "
        "object (e.g. an empty-base optimization was lost, or a member/base was "
        "inserted ahead of it) without the base list reordering. The `this` "
        "pointer adjustment for that base and every field after it shifts; old "
        "binaries read the wrong addresses.",
        description_template="Base class '{detail}' moved within '{name}' ({old} → {new} bits). The `this`-pointer adjustment for that base and the offset of every field after it shift; existing binaries read the wrong addresses.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "base_class_position_changed",
        _B,
        impact="The base classes were reordered. If that moves a base inside the object, already-built consumers adjust `this` by the old offset and reach the wrong data or vtable. Reordering empty bases can leave every offset unchanged; the base names alone do not show which case applies.",
        description_template="Base class order reordered: {name} — this-pointer adjustments changed",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "base_class_virtual_changed",
        _B,
        impact="A base class's virtual-inheritance mode changed (virtual ↔ "
        "non-virtual); this changes how the base subobject is "
        "located (a fixed offset for non-virtual inheritance vs. a "
        "vtable/vbase-offset lookup for virtual inheritance), so old "
        "code compiled against the previous scheme locates the base "
        "subobject incorrectly.",
        description_template="Base class virtual inheritance changed: {name} — {detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "default_template_arg_changed",
        _B,
        impact="A default template argument changed (e.g. `Distance = "
        "minkowski_distance<Float>` → `Distance = euclidean_distance<Float>`). "
        "Consumer source compiles unchanged but the substituted instantiation "
        "type differs, producing a different mangled symbol. The library "
        "ships only one instantiation; consumers built against the old "
        "default reference a symbol that no longer exists. Unlike function "
        "default parameter changes (NO_CHANGE), template default arguments "
        "ARE part of the substituted type and affect mangling.",
        description_template="Template instantiation '{name}' substitutes to different arguments than its surviving sibling '{detail}'. This is consistent with a change to a default template argument in the declaring header: consumer source compiles unchanged, but the substituted mangled symbol differs. Consumers built against the old default get unresolved symbols.",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "enum_became_scoped",
        _A,
        impact="A plain enum became a scoped `enum class`/`enum struct`. "
        "Unqualified enumerator lookup (`Red` instead of `Color::Red`) "
        "and implicit conversion to the underlying integer type both "
        "stop compiling — a source break, not a binary one (the "
        "underlying representation is unchanged). (An explicit cast "
        "from an integer to the enum was never implicit either way —  "
        "only the enum-to-integer direction changes here.)",
        description_template="Enum became scoped: {name} — unqualified enumerator lookup and implicit int conversion no longer compile",
        entity=_ENT.ENUM,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "enum_deprecated_added",
        _C,
        impact="Code that names the enum now gets a deprecation warning. Built consumers are unaffected. A consumer that builds with warnings as errors (-Werror=deprecated-declarations) stops compiling.",
        description_template="Enum marked deprecated: {name} ({detail})",
        entity=_ENT.ENUM,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "enum_deprecated_removed",
        _C,
        impact="Enum type's [[deprecated]] marker was removed; the "
        "compiler warning stops, with no effect on the enum's ABI.",
        description_template="Enum no longer marked deprecated: {name}",
        entity=_ENT.ENUM,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "enum_last_member_value_changed",
        _R,
        impact="The sentinel (MAX/COUNT) value changed. A consumer that sized an array or loop by the old value does not cover the new enumerators.",
        description_template="Enum member value changed: {name}::{detail}",
        entity=_ENT.ENUM,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "enum_lost_scoped",
        _R,
        impact="A scoped `enum class`/`enum struct` became a plain enum. "
        "Existing qualified-name source (`Color::Red`) still compiles, "
        "but implicit conversion to the underlying integer type "
        "silently reappears — code that relied on the scoped enum's "
        "type safety to reject stray integer comparisons/arithmetic no "
        "longer gets that protection, a silent behavior change to "
        "review rather than a hard break.",
        description_template="Enum lost scoped status: {name} — implicit int conversion silently reappears",
        entity=_ENT.ENUM,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "enum_member_added",
        _C,
        is_addition=True,
        impact="Existing enumerators keep their meaning for built consumers. A switch without a default case may not handle the new value. If inserting it renumbered other enumerators, each of those is reported as its own finding.",
        description_template="Enum member added: {name}::{detail}",
        entity=_ENT.ENUM,
        contract_subject=_CS.DECLARATION,
        operation=_OP.ADDED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "enum_member_removed",
        _B,
        impact="Old code uses a constant that no longer exists; compile error for source, stale value for binaries.",
        description_template="Enum member removed: {name}::{detail}",
        entity=_ENT.ENUM,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "enum_member_renamed",
        _A,
        impact="Enumerator name changed but value is the same; source code using old name won't compile.",
        policy_overrides={"sdk_vendor": _C},
        description_template="Enum member renamed: {name}::{old} → {new} (value={detail})",
        entity=_ENT.ENUM,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "enum_member_value_changed",
        _B,
        impact="Old binaries use stale numeric values; logic comparisons and switch statements silently break.",
        description_template="Enum member value changed: {name}::{detail}",
        entity=_ENT.ENUM,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "experimental_graduated",
        _C,
        is_addition=True,
        impact="A declaration that previously lived under an `experimental::` "
        "(or similar) namespace is now also available at a stable name "
        "in the same library, while the experimental alias is retained. "
        "Compatible: existing consumers keep compiling; new consumers "
        "are encouraged to migrate to the stable name.",
        description_template="Experimental {detail} '{old}' graduated to stable name '{new}'; experimental alias retained.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        entity_from_field="entity_discriminator",
        operation=_OP.ADDED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "experimental_removed_without_replacement",
        _A,
        impact="A declaration that previously lived under an `experimental::` "
        "(or similar) namespace was removed and no declaration with "
        "the same leaf name appears under a stable namespace in the "
        "new headers. Consumers that depended on the experimental name "
        "no longer compile. The mangled name change is the same as a "
        "func_removed/type_removed for an instantiated template, but "
        "the experimental graduation pattern is named explicitly so "
        "users see whether a replacement was published.",
        description_template="Experimental {detail} '{old}' was removed and no {detail} with leaf '{name}' was published at a stable namespace in the new headers.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        entity_from_field="entity_discriminator",
        operation=_OP.REMOVED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "field_became_const",
        _A,
        impact="The field is now const, so source that assigns to it no longer compiles. Its size and offset are not affected by the qualifier, so built consumers keep working.",
        description_template="Field became const: {name}::{detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "field_became_mutable",
        _C,
        impact="The field can now be modified through a const object. The layout is unchanged, but code that relied on a const reference staying unmodified, for example across threads, loses that guarantee.",
        description_template="Field became mutable: {name}::{detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "field_became_volatile",
        _R,
        impact="The field is now volatile. The layout is unchanged. Recompiled code performs every access and no longer caches the value, while already-built consumers may still cache it.",
        description_template="Field became volatile: {name}::{detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "field_bitfield_changed",
        _B,
        impact="Bit-field width or offset changed; old code reads/writes wrong bits.",
        description_template="Bitfield layout changed: {name}::{detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "field_default_initializer_changed",
        _C,
        impact="A field's default member initializer value changed. Existing "
        "source still compiles; objects default-constructed against the "
        "new header silently pick up the new value.",
        description_template="Field default initializer changed: {name}::{detail} ({old} → {new})",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "field_default_initializer_removed",
        _R,
        impact="A field's default member initializer was removed. A "
        "default-initialized object (or a member otherwise left "
        "unset by a defaulted/user constructor that never touches "
        "it) now leaves the member with indeterminate value instead "
        "of the old default — a silent correctness risk, not a "
        "compile break. (Aggregate initialization with the member "
        "omitted is unaffected: an omitted aggregate element is "
        "still copy-initialized from an empty initializer list, not "
        "left indeterminate.)",
        description_template="Field lost its default initializer: {name}::{detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "field_deprecated_added",
        _C,
        impact="Code that accesses the field now gets a deprecation warning. Built consumers are unaffected. A consumer that builds with warnings as errors (-Werror=deprecated-declarations) stops compiling.",
        description_template="Field marked deprecated: {name}::{detail} ({new})",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "field_deprecated_removed",
        _C,
        impact="A field's [[deprecated]] marker was removed; the compiler "
        "warning stops, with no effect on the field's layout.",
        description_template="Field no longer marked deprecated: {name}::{detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "field_lost_const",
        _C,
        impact="The field is no longer const. The layout is unchanged and existing source still compiles, but code can no longer assume that the value never changes.",
        description_template="Field lost const: {name}::{detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "field_lost_mutable",
        _A,
        impact="The field can no longer be modified through a const object, so source that does this no longer compiles. The layout is unchanged.",
        description_template="Field lost mutable: {name}::{detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "field_pointee_qualifier_changed",
        _A,
        impact="A field's pointer or reference type gained or lost "
        "const/volatile on the data it points to (`char *name` -> "
        "`const char *name`). Size, alignment and offset are unchanged, so "
        "built binaries keep working, but source code breaks in either "
        "direction: with a gained qualifier, `char *p = s.name;` no longer "
        "compiles; with a lost one, storing a pointer to const data into "
        "the field no longer compiles.",
        description_template="Field pointee qualifier changed: {name}::{detail}: {old} → {new}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "field_lost_volatile",
        _R,
        impact="The field is no longer volatile. The layout is unchanged, but recompiled code may cache or reorder accesses, which breaks code that needs every access to reach memory, such as device registers.",
        description_template="Field lost volatile: {name}::{detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "class_template_friend_removed",
        _A,
        impact="A class template that relied on friendship can no longer access the record's private or protected members.",
        description_template="Class-template friendship removed from {name}: {old}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "aggregate_designator_order_changed",
        _A,
        impact="An initializer naming multiple aggregate members in their old declaration order can no longer compile.",
        description_template="Aggregate designator order changed: {name} ({old} → {new})",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "aggregate_initialization_lost",
        _A,
        impact="A class that was an aggregate gained a constructor. Source that "
        "initializes its members with braces (`T t{1, 2}`) or by name "
        "(`T t{.a = 1}`) no longer compiles, unless a constructor takes the same list.",
        description_template="Class {name} is no longer an aggregate",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "template_parameter_list_changed",
        _A,
        impact="A template no longer accepts every template argument list it did: "
        "a parameter was removed, changed its kind or type, or a condition such as "
        "`enable_if` was added. Source that wrote or deduced such a list no longer "
        "compiles.",
        description_template="Template parameters changed: {name} ({old} → {new})",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        entity_from_field="entity_discriminator",
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "field_renamed",
        _A,
        impact="Field name changed but offset is the same; source code using old name won't compile.",
        policy_overrides={"sdk_vendor": _C},
        description_template="Field renamed: {name}::{old} → {new}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "flexible_array_member_changed",
        _C,
        impact="A trailing flexible array can change while the fixed-size prefix "
        "stays stable. Retyping its element can change indexing and the storage "
        "clients allocate for the array.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "func_cv_changed",
        _B,
        impact="The const/volatile qualifier of a member function is part of its mangled name, so the old symbol disappears and already-linked consumers fail to resolve it. Rebuilt source also fails where it calls a function that is no longer const through a const object.",
        description_template="CV qualifier changed: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "func_pure_virtual_added",
        _B,
        impact="Consumer classes that derive from this one do not implement the new function, so they stay abstract and no longer compile. Already-built derived classes have a vtable without the new slot, so a call through it reads past the end of the table or reaches the wrong function.",
        description_template="Function became pure virtual: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "func_ref_qual_changed",
        _B,
        impact="Ref-qualifier (&/&&) on a member function changed; this alters the "
        "Itanium C++ ABI mangled name and overload resolution, so old binaries "
        "link to the wrong symbol or fail to resolve it.",
        description_template="Ref-qualifier changed: {name} ({old} → {new})",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "func_static_changed",
        _B,
        impact="Static and non-static member functions are called differently: only the non-static one takes an implicit `this`. A caller built for the other form passes its arguments in the wrong positions.",
        description_template="Static qualifier changed: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "inline_body_references_renamed_member",
        _B,
        impact="An inline public accessor (header-emitted into every consumer "
        "binary) reaches into a pimpl/detail member by name. That member "
        "was renamed in the implementation type, and although the inline "
        "accessor's body was updated in lockstep in the new header, "
        "consumers compiled against the OLD header have the old field "
        "name baked into their binary. At runtime, the inline body "
        "accesses a field at the wrong offset (or by a name that no "
        "longer exists), producing silent wrong data or crashes.",
        description_template="Public class '{name}' has inline accessors {detail} by name. Field '{old}' was renamed to '{new}' in the new internal layout. Consumers compiled against the old header have the old member name baked into their inline accessor bodies; running against the new library reads the wrong offset or fails to resolve the member.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "inline_namespace_version_bumped",
        _B,
        impact="A header-declared symbol or type lives under a versioned "
        "inline namespace (e.g. `inline namespace _V1`) and the "
        "version segment shifted (`_V1` → `_V2`). Declarations look "
        "identical to consumers but every newly compiled TU produces "
        "a different mangled symbol; old TUs in the same program ODR-"
        "violate against new TUs. Specialisation of inline_namespace_"
        "moved that fires from declared-name evidence (works even "
        "when the library ships no .so).",
        description_template="Inline namespace version bumped: '{old}' → '{new}' (version segment changed from {detail}); mangled names change so old and new TUs of the same program ODR-violate.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        entity_from_field="entity_discriminator",
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "mandatory_template_param_added",
        _A,
        impact="A function or class template parameter that was defaulted "
        "(or deduced) became mandatory. Consumer source that wrote "
        "`Foo<int>` without supplying the new parameter no longer "
        "compiles. Mangled symbols also change because the "
        "instantiation tuple differs.",
        description_template="Template '{name}' minimum effective argument count grew from {old} to {new}. Consumers that wrote '{name}<...{old} args...>' without supplying the new parameter no longer compile.",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        entity_from_field="entity_discriminator",
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "polymorphic_type_non_virtual_dtor",
        _R,
        impact="A type with virtual methods (it has a vtable) is used as a factory "
        "return or base class but declares no virtual destructor. Deleting "
        "a derived object through a base pointer is undefined behaviour: the "
        "derived destructor never runs and the wrong amount of memory may be "
        "freed. Declare the base destructor `virtual`.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "removed_const_overload",
        _A,
        impact="Const overload removed; source code calling const version breaks.",
        policy_overrides={"sdk_vendor": _C},
        description_template="Const method overload removed: {name} (non-const version still exists)",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "rtti_inheritance_changed",
        _B,
        impact="The class's type information (`_ZTI`) changed size, which means its base classes changed in kind or number. That moves members, the vtable and the adjustment of `this`, so already-built derived classes and code that holds the class by value use the wrong offsets.",
        description_template="RTTI typeinfo for '{name}' changed size: {old} → {new} bytes ({detail}). The base-class shape changed, which shifts this-pointer adjustments, member offsets, and the vtable. Detected from the ELF symbol size without debug info.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_B_ELF,),
    ),
    _E(
        "source_level_kind_changed",
        _C,
        impact="The type is now declared with `class` instead of `struct`, or the reverse. Neither layout nor Itanium mangled names depend on this, and source that uses the other keyword still compiles. MSVC encodes the keyword in mangled names; there the renamed exports are reported as their own findings, as are changes of default access.",
        description_template="Aggregate kind changed: {name} ({old} → {new})",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "standard_layout_lost",
        _R,
        impact="A type stopped being standard-layout (e.g. it gained a mix of access "
        "specifiers, a base with members, or virtual members). `offsetof` and "
        "C interoperability are no longer guaranteed and tail-padding reuse "
        "rules change; review code that relies on the C-compatible layout.",
        description_template="'{name}' is no longer standard-layout. `offsetof` and C interoperability are no longer guaranteed and tail-padding reuse rules change; review code relying on the C-compatible layout.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "struct_alignment_changed",
        _B,
        impact="Struct alignment changed; may cause misaligned access in embedded structs.",
        description_template="Struct alignment changed: {name} ({old} → {new})",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
        relations=KindRelations(
            subsumed_by=(Subsumption("type_alignment_changed", SubsumptionKey.ENTITY),)
        ),
    ),
    _E(
        "struct_field_offset_changed",
        _B,
        impact="Field moved to different offset; old code accesses wrong memory.",
        description_template="Field offset changed: {name}::{detail} (+{old} → +{new})",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
        relations=KindRelations(
            subsumed_by=(
                Subsumption("type_field_offset_changed", SubsumptionKey.ENTITY_FIELD),
            )
        ),
    ),
    _E(
        "struct_field_removed",
        _B,
        impact="Field removed from struct; old code accessing it reads/writes garbage.",
        description_template="Struct field removed: {name}::{detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
        observable_at=(_OBS_DH,),
        relations=KindRelations(
            subsumed_by=(
                Subsumption("type_field_removed", SubsumptionKey.ENTITY_FIELD),
            )
        ),
    ),
    _E(
        "struct_field_type_changed",
        _B,
        impact="Field type changed in binary; old code misinterprets the field data.",
        description_template="Field type changed: {name}::{detail} {old} → {new}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
        relations=KindRelations(
            subsumed_by=(
                Subsumption("type_field_type_changed", SubsumptionKey.ENTITY_FIELD),
                Subsumption("union_field_type_changed", SubsumptionKey.ENTITY_FIELD),
            )
        ),
    ),
    _E(
        "struct_size_changed",
        _B,
        impact="sizeof(T) changed in debug info; confirms layout break visible at binary level.",
        description_template="Struct size changed: {name} ({old} → {new} bytes)",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
        relations=KindRelations(
            subsumed_by=(Subsumption("type_size_changed", SubsumptionKey.ENTITY),)
        ),
    ),
]
