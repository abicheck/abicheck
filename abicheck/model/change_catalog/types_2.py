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


"""Ordinal part 2 of ``types.py``'s entry list -- not a separate owner.

``types.py`` remains the taxonomy and the single public name
(``TYPES_ENTRIES``); see its docstring for this taxonomy's scope, its
boundary against the other four, and the methodology the entries were
categorized by. This file holds a contiguous slice of that one list and
claims no responsibility of its own, so nothing should import it directly.

The split is by declaration-order line position, not by concern, purely so
each file stays under ADR-061's 800-line ceiling -- the same reason and the
same shape as ``kind_names_{1,2,3}.py``, whose own docstring records that an
ordinal split is the right tool when the content is a data table rather than
behavior. Partitioning *this* list by a named sub-concern would be a
different change: it would move the D9 ownership boundary that
``symbols``/``types``/``platform``/``build``/``source`` already draws, and
the "Adding a new ChangeKind" procedure names those five modules by name.
"""

from __future__ import annotations

from .observability import (
    ELF_X86_64,
    Arch,
    ObservabilityCondition,
    Platform,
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

_OBS_B_ELF_MACHO = observable(
    ("B",),
    condition=ObservabilityCondition(
        platform=frozenset({Platform.ELF, Platform.MACHO})
    ),
)
_OBS_B = observable(("B",))
_OBS_B_ELF_X86_64 = observable(("B",), condition=ELF_X86_64)
_OBS_H_HEADER = observable(
    ("B", "H"),
    rationale="a header-level fact: the public header declares the opaque type or typedef; neither the export table nor DWARF carries it",
)
_OBS_B_ELF = observable(
    ("B",), condition=ObservabilityCondition(platform=frozenset({Platform.ELF}))
)
_OBS_H = observable(
    ("B", "H"), rationale="declaration-only fact: visible in the public header"
)
# G7: the initial value is read from an ELF object's own section bytes, so a
# binary-only ELF snapshot carries it without DWARF or a header. PE and Mach-O
# binary-only dumps record no such bytes, so they keep the declaration-backed
# alternatives (see ``var_value_changed``).
_OBS_DH_PEMACHO = observable(
    ("B", "D"),
    ("B", "H"),
    rationale="layout or type fact: DWARF and the public header both carry it",
    condition=ObservabilityCondition(platform=frozenset({Platform.PE, Platform.MACHO})),
)
_OBS_DH_ELF_AARCH64 = observable(
    ("B", "D"),
    ("B", "H"),
    rationale="DWARF or headers carry virtual-base order where the ELF word reader is unavailable",
    condition=ObservabilityCondition(
        platform=frozenset({Platform.ELF}), arch=frozenset({Arch.AARCH64})
    ),
)
_OBS_B_ELF = observable(
    ("B",), condition=ObservabilityCondition(platform=frozenset({Platform.ELF}))
)
_OBS_DH = observable(
    ("B", "D"),
    ("B", "H"),
    rationale="layout or type fact: DWARF and the public header both carry it",
)

TYPES_ENTRIES_2: list[ChangeKindMeta] = [
    _E(
        "std_reexport_removed",
        _A,
        impact="A public header used to re-export a name from `std::` "
        "(e.g. `using std::execution::par;`) and the re-export was "
        "deleted in the new headers. Consumer source that referenced "
        "the library-qualified name (`lib::par`) no longer compiles "
        "even though the underlying `std::par` is still available. "
        "Source break only — no symbol disappears, but every TU that "
        "named the library alias must be edited.",
        description_template="Public re-export '{name}' of standard-library entity '{detail}' was removed. Consumer code that named '{name}' no longer compiles; '{detail}' is still available under its std:: name.",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "stdlib_implementation_changed",
        _R,
        impact="The two artifacts were built against different C++ standard-library "
        "implementations (e.g. libstdc++ vs libc++, or vs MSVC STL). The "
        "standard does not guarantee ABI compatibility across implementations: "
        "any public type embedding a std:: container/string by value gets a "
        "different layout, and inline std:: code can ODR-conflict. Pin a single "
        "implementation or rebuild consumers against the matching runtime.",
        entity=_ENT.BINARY,
        contract_subject=_CS.BINARY_WIDE,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_B,),
    ),
    _E(
        "struct_packing_changed",
        _B,
        impact="Packing attribute changed; field offsets differ from what old code expects.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "sycl_overload_set_removed",
        _B,
        impact="A family of public overloads that take a SYCL queue as the first "
        "parameter was removed in bulk (typical when DPC++ support is "
        "disabled at build time). Reported as one grouped finding rather "
        "than N independent func_removed entries to make the deployment-"
        "level event ('the GPU/SYCL overload family was withdrawn') "
        "visible at a glance.",
        description_template="SYCL overload family withdrawn: {detail}. This is the deployment-level event 'DPC++ build disabled' rather than independent API removals — consumers built against the SYCL surface need a DPC++-enabled rebuild.",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
    ),
    _E(
        "tag_type_renamed",
        _A,
        observable_at=(_OBS_DH,),
        impact="An empty tag struct (zero fields, no methods) used solely for "
        "template specialization was renamed. Source naming the old tag no "
        "longer compiles. Layout-based detectors see no change because the "
        "type has no layout; when an exported explicit instantiation "
        "referenced the old tag it is re-mangled and the old symbol "
        "disappears -- that binary break is reported by the removal "
        "findings for those symbols (func_removed / "
        "instantiation_missing_from_binary), not by this one. Common with "
        "method::* / task::* tag families.",
        description_template="Empty tag struct '{old}' renamed to '{new}'. The type has no fields or vtable, so layout-based detectors see no change, but {detail}. Consumers built against the old header fail to resolve the instantiation at load time.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "tail_padding_reuse_changed",
        _R,
        observable_at=(_OBS_H,),
        impact="The type's data size (the bytes its own members occupy, excluding "
        "trailing tail padding) changed while sizeof stayed the same. A derived "
        "class may reuse a base's tail padding, so this can silently shift a "
        "derived layout even though the base's sizeof is unchanged.",
        description_template="'{name}' data size changed ({old} → {new} bits) while sizeof stayed {detail} bits. A derived class may reuse this type's tail padding, so a derived layout can shift even though sizeof is unchanged.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "template_param_type_changed",
        _B,
        observable_at=(_OBS_DH,),
        impact="A type argument inside a template parameter changed, for example `std::vector<int>` became `std::vector<long>`. The two instantiations usually differ in layout or interface, so an already-built caller passes data the library reads differently. Only the type names were compared, not the two layouts.",
        description_template="Template parameter inner type changed: {name} param {detail} ({old} → {new})",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "template_return_type_changed",
        _B,
        observable_at=(_OBS_DH,),
        impact="A type argument inside the returned template type changed, for example `std::vector<int>` became `std::vector<long>`. The two instantiations usually differ in layout or interface, so an already-built caller misreads the result. Only the type names were compared, not the two layouts.",
        description_template="Template return type inner argument changed: {name} ({old} → {new})",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "trivially_copyable_lost",
        _B,
        impact="A type stopped being trivially copyable (e.g. a user-declared "
        "copy/move constructor, destructor, or a non-trivial member was added). "
        "A type with a non-trivial copy or move constructor or destructor is "
        "passed and returned by value through a hidden reference instead of in "
        "registers, so every function that takes or returns it by value changes. "
        "When no signature uses the type by value, or only an assignment operator "
        "made the difference, calls are unchanged and only source that requires "
        "the trait (`std::atomic<T>`, `std::bit_cast`) stops compiling.",
        description_template="'{name}' is no longer trivially copyable. A type whose copy, move or destruction is non-trivial is passed and returned by value differently (via a hidden reference / not in registers).",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "type_added",
        _C,
        is_addition=True,
        impact="New type available; existing binaries are unaffected.",
        description_template="New type: {name}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.ADDED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "base_class_access_narrowed",
        _A,
        impact="A base-class specifier became more restrictive (public -> protected/private or protected -> private). Code that converts a derived pointer or reference to the base, or uses the base's members through the derived type, no longer compiles. When a public base becomes nonpublic, an existing binary can also lose a successful dynamic cross-cast or stop matching a base-class exception handler, even with identical exported names. Headers or DWARF state the access.",
        description_template="Base class access narrowed: {name}: base {detail} {old} → {new}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "type_base_changed",
        _B,
        impact="The base list changed. A base that takes space moves the derived members and vtable pointers, so already-built consumers use wrong offsets. When every member and existing base is recorded at its old offset, as with an added empty base, already-built consumers are unaffected; losing an accessible base still breaks source that converts to it.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "type_became_abstract",
        _A,
        impact="A class/struct gained a pure virtual function (directly or via "
        "an inherited one newly left unimplemented), making it abstract. "
        "Source that directly instantiates the type (`Foo obj;`, "
        "`new Foo()`) no longer compiles. Not recorded in DWARF/the "
        "binary, so detected only in header (castxml) mode.",
        description_template="Class became abstract: {name} — direct instantiation no longer compiles",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "type_became_final",
        _A,
        impact="A class/struct gained the `final` specifier. Any consumer that "
        "derives from it (`class D : public C`) no longer compiles. The "
        "type layout and mangled names are unchanged so already-built "
        "binaries keep running, but recompilation against the new header "
        "fails — a source/API break. Invisible to binary analysis: "
        "`final` is not recorded in DWARF or the object file, so this is "
        "detected only in header (castxml) mode.",
        description_template="Class gained `final` specifier: {name} — consumers that derive from it no longer compile",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "type_became_opaque",
        _A,
        impact="The public header no longer defines the type, only declares it. "
        "Code that creates one, reads a member or names an enumerator does not "
        "compile any more. A built consumer keeps the size, offsets and values it "
        "compiled in, and works only while the library keeps them too. Where "
        "debug information on both sides defines the type, a change is reported "
        "on its own. Otherwise `layout_unverifiable` says that nobody compared "
        "them.",
        description_template="Type became opaque (forward-declaration only): {name} — code that needs its definition no longer compiles",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "type_deprecated_added",
        _C,
        impact="Code that names the type now gets a deprecation warning. Built consumers are unaffected. A consumer that builds with warnings as errors (-Werror=deprecated-declarations) stops compiling.",
        description_template="Type marked deprecated: {name} ({detail})",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "type_deprecated_removed",
        _C,
        impact="Type's [[deprecated]] marker was removed; the compiler "
        "warning stops, with no effect on the type's ABI.",
        description_template="Type no longer marked deprecated: {name}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "type_field_added",
        _B,
        impact="The new field changes the type's layout. Fields placed after it move, and the type may grow, so already-built consumers read, write or allocate it with the old layout.",
        description_template="Field added: {name}::{detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "type_field_added_compatible",
        _C,
        is_addition=True,
        impact="The field was added without moving existing ones. Already-built consumers keep working, but they do not know the field and leave it uninitialized.",
        description_template="Field added: {name}::{detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.ADDED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "type_field_offset_changed",
        _B,
        impact="Old code reads/writes fields at stale offsets; silent data corruption.",
        description_template="Field offset changed: {name}::{detail} ({old} → {new} bits)",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "type_field_removed",
        _B,
        impact="Old code accesses a field that no longer exists at the expected offset; reads garbage or writes out of bounds.",
        description_template="Field removed: {name}::{detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "type_field_type_changed",
        _B,
        impact="Field has different size or representation; old code misinterprets the data.",
        description_template="Field type changed: {name}::{detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "type_kind_changed",
        _B,
        impact="The type changed between a struct or class and a union. Struct members follow each other while union members overlap, so built consumers normally read and write members at the wrong place. The layout stays the same only when every member keeps offset 0 and the size is unchanged, as with a single member.",
        description_template="Aggregate kind changed: {name} ({old} → {new})",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "type_lost_abstract",
        _C,
        impact="The class can now be instantiated directly, which existing code never did, so nothing breaks by itself. If it stopped being abstract because a pure virtual function was removed, that removal is reported as its own finding.",
        description_template="Class lost abstract status: {name}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "type_lost_final",
        _R,
        impact="A class/struct lost the `final` specifier. Deriving from it is "
        "now allowed and previously-valid source still compiles, so this "
        "is not a source break. The risk is on already-compiled consumers: "
        "code built while the class was `final` may have had its virtual "
        "calls *devirtualized*, and if a later version introduces a "
        "subclass that overrides, those old binaries keep dispatching "
        "statically to the wrong target. KDE's C++ binary-compatibility "
        "policy lists removing `final` as a change to avoid; surfaced as a "
        "deployment risk for review rather than a hard break.",
        description_template="Class lost `final` specifier: {name}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "type_removed",
        _A,
        impact="Source that names the type no longer compiles. A type has no symbol of "
        "its own: if functions or objects that used it went away, those are "
        "reported as removals in their own right (and carry the binary "
        "verdict); the type's disappearance alone is a source break.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "type_size_changed",
        _B,
        impact="Old code allocates or copies the type with the old size; heap/stack corruption, out-of-bounds access.",
        description_template="Size changed: {name} ({old} → {new} bits)",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "type_visibility_changed",
        _B,
        impact="A type's visibility attribute changed, affecting whether "
        "its typeinfo/vtable symbols are exported from the shared "
        "library; a consumer relying on RTTI (dynamic_cast, typeid, "
        "exception matching) or virtual dispatch across the library "
        "boundary can fail to find the expected typeinfo/vtable once "
        "the visibility narrows.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "type_vtable_changed",
        _B,
        impact="The observed virtual-interface sequence changed. Added, removed, "
        "replaced, or reordered entries can affect fixed vtable offsets; inspect "
        "the recorded delta. An append-only header sequence does not by itself "
        "prove the emitted layout or all consumers are compatible.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "typedef_base_changed",
        _B,
        impact="Underlying type changed; old code using the typedef operates on wrong representation.",
        description_template="Typedef base type changed: {name}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "typedef_added",
        _C,
        is_addition=True,
        impact="New typedef/alias available to source; a typedef is never encoded in a "
        "binary, so existing binaries are unaffected.",
        description_template="Typedef added: {name}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.ADDED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "typedef_removed",
        _A,
        impact="Source that names the typedef no longer compiles. A typedef is never "
        "encoded in a binary (mangled names and debug layouts use the type it "
        "names), so already-built consumers are unaffected by the removal "
        "itself; any signature or layout that changed with it is reported by "
        "its own finding.",
        description_template="Typedef removed: {name}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "typedef_version_sentinel",
        _C,
        observable_at=(_OBS_H_HEADER,),
        impact="Typedef name encodes a version number (e.g. png_libpng_version_1_6_46) — "
        "this is a compile-time sentinel that changes every release by design; "
        "it is never exported as an ELF symbol and does not affect binary ABI.",
        description_template="Version-stamped typedef removed (compile-time sentinel, not an ABI break): {name}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
    ),
    _E(
        "union_field_added",
        _C,
        is_addition=True,
        impact="The union gained an alternative. Existing alternatives keep their place at offset 0, so old code still reads and writes them correctly. If the new one makes the union larger or more strictly aligned, that is reported as its own finding.",
        description_template="Union field added: {name}::{detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.ADDED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "union_field_removed",
        _B,
        impact="Old code accessing removed alternative reads uninitialized memory.",
        description_template="Union field removed: {name}::{detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "union_field_type_changed",
        _B,
        impact="Old code interprets the union member with wrong type layout.",
        description_template="Union field type changed: {name}::{detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "union_first_member_changed",
        _R,
        impact="Another member is now declared first in the union. Every member still starts at offset 0, so built consumers are unaffected. A consumer that is rebuilt and writes `{value}` without naming a member initializes the new first member, with a conversion or other bits.",
        description_template="First member of {name} changed: {old} → {new}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "unnamed_type_in_public_abi",
        _R,
        observable_at=(_OBS_B_ELF,),
        impact="An exported symbol embeds an unnamed type in its mangled name — a lambda closure (`Ul…E_`) or an unnamed struct/enum (`Ut…_`). The Itanium mangling of unnamed types is per-translation-unit and compiler-ordering dependent (recompiling, or merely reordering unrelated declarations, can renumber `{lambda#1}` → `{lambda#2}`), so exporting one is an ABI time bomb: a rebuilt consumer can fail to resolve the symbol.",
        description_template="Unnamed type leaks into the public ABI: {name} ({detail}) — its mangled name is compiler-ordering-fragile",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "unspecified_return_now_named",
        _C,
        impact="A function's return type changed from an unspecified "
        "placeholder (a deduced `auto`, a lambda closure, an unnamed "
        "class) to a named type. Every caller could only hold the old "
        "result through `auto` (an unnamed type cannot be spelled), and "
        "`auto` still deduces the new one, so existing source keeps "
        "compiling; the return type becomes a nameable part of the "
        "interface. The mangled name of a non-template function does not "
        "encode its return type, so its symbol is unchanged. What the "
        "change does to the returned object (its type, its layout) is "
        "reported by the return-type and template findings, not here; the "
        "reverse direction, a named return becoming unnameable, is a "
        "return-type change reported by `func_return_changed`.",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "used_reserved_field",
        _C,
        observable_at=(_OBS_DH,),
        impact="A reserved field now carries data. The layout is normally unchanged, but an old caller that never initialized the field can pass indeterminate bytes that the new library interprets, and an old reader can see non-zero data where it expected padding.",
        description_template="Reserved field put into use: {name}::{old} → {new}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "var_value_changed",
        _C,
        observable_at=(_OBS_B_ELF, _OBS_DH_PEMACHO),
        impact="The variable has a new initial value. This changes behaviour, not the ABI. Consumers that had the old value compiled in keep using it until they are recompiled.",
        description_template="Global data initializer changed: {name} ({old} → {new})",
        entity=_ENT.VARIABLE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "virtual_base_offset_changed",
        _B,
        impact="A class's virtual bases were reordered with the base set unchanged, "
        "so the virtual-base offset table (vbase offsets stored in the "
        "vtable) is laid out in a different order. Old binaries load the "
        "adjustment word at the slot fixed when they were compiled. A reordered "
        "slot can return the displacement of a different subobject. "
        "Detected from anchored public RTTI and vtable words (L0) or from "
        "virtual-inheritance declarations (L1/L2). A pure "
        "virtual-base reorder is invisible to the non-virtual "
        "base_class_position_changed check.",
        description_template="Virtual base order changed for '{name}': {old} → {new} — vbase offset table reordered; old binaries mis-adjust `this` to virtual bases",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_B_ELF_X86_64, _OBS_DH_ELF_AARCH64, _OBS_DH_PEMACHO),
    ),
    _E(
        "virtual_method_added",
        _B,
        impact="A new virtual method was added to a class that already exists across "
        "versions. If the class had no virtuals it gains a hidden vtable pointer "
        "(its size and field offsets shift); if it was already polymorphic the new "
        "slot grows/relayouts the vtable. Either way derived classes compiled "
        "against the old layout dispatch through the wrong slots and old binaries "
        "embedding the type read the wrong offsets. This is the KDE "
        '"do not add virtuals to a non-leaf class" rule, caught even when the '
        "snapshot carries no diff-able vtable array (DWARF/symbol-only mode).",
        description_template="New virtual method added to existing class {detail}: {new} — grows/relayouts the vtable, breaking derived classes and old binaries",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "vptr_introduced",
        _B,
        impact="A previously non-polymorphic class gained its first virtual function, "
        "so the compiler prepends a vtable pointer. sizeof grows and every data "
        "member's offset shifts by a pointer width; existing binaries that embed "
        "or derive from the type are laid out incompatibly.",
        description_template="'{name}' gained a vtable pointer (became polymorphic). sizeof grows and every data member's offset shifts by a pointer width; binaries that embed or derive from the type are laid out incompatibly.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "vtable_slot_count_changed",
        _B,
        impact="The class's emitted vtable changed size: virtual functions were added or removed, or its inheritance changed. Already-built consumers call virtual functions by fixed position, so they may call the wrong function or read past the end of the table. The size alone does not show which entry moved.",
        description_template="Vtable for '{name}' changed size: {old} → {new} bytes ({detail}). Virtual functions were net added or removed, or the inheritance shape changed — the symbol size cannot distinguish them; existing binaries dispatch through fixed vtable offsets and may call the wrong slot. Detected from the ELF symbol size without debug info.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_B_ELF_MACHO,),
    ),
    _E(
        "secondary_destructor_entry_effect_changed",
        _R,
        impact="A retained secondary C++ destructor route gained or lost an entry update "
        "to state read by a retained exported function. Callers observing that state "
        "may see a different value after destruction.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_B_ELF_X86_64,),
    ),
    _E(
        "vtable_thunk_offset_changed",
        _B,
        impact="A virtual-override thunk's this-pointer adjustment offset changed "
        "(e.g. `_ZThn8_` → `_ZThn16_` for the same target method). In the "
        "Itanium C++ ABI a thunk fixes up `this` when a call arrives through "
        "a secondary base's vtable, and the adjustment is baked into the "
        "ABI visible to already-compiled consumers. A fixed offset can change "
        "when a base subobject moves. A virtual adjustment also encodes the "
        "displacement of a vtable lookup, which may change when entries are "
        "reordered. Thunk names record the encoded adjustment. A verified "
        "receiver or result thunk and its vtable can also show an incorrect "
        "receiver or returned subobject while the symbol name and vtable size stay the same.",
        description_template="Vtable thunk offset changed for {name}: {old} → {new} — a base subobject moved; old binaries mis-adjust `this` on virtual dispatch",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_B_ELF_MACHO,),
    ),
    _E(
        "vtable_thunk_set_changed",
        _B,
        impact="A method that persists across versions gained or lost an "
        "exported adjustment thunk. The change can come from a secondary-base "
        "override or from symbol visibility alone. Losing an exported thunk "
        "can prevent clients that link to it from loading. Check virtual "
        "dispatch separately for clients that use the vtable slot.",
        description_template="Vtable thunk set changed for {name}: {detail}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_B_ELF_MACHO,),
    ),
    _E(
        "vtt_slot_count_changed",
        _B,
        impact="A class's VTT (virtual-table-table, `_ZTT`) object changed size. "
        "The VTT is the construction scaffolding the Itanium ABI uses to "
        "initialize the vtable pointers of virtual bases during "
        "construction/destruction; its size encodes the number of "
        "sub-vtables. A change means the virtual-inheritance shape changed, "
        "so a constructor compiled against the old VTT installs the wrong "
        "vptrs. Recovered from the `_ZTT` symbol size alone (no DWARF).",
        description_template="VTT size changed for '{name}': {old} → {new} bytes — virtual-base construction scaffolding changed",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_B_ELF_MACHO,),
    ),
    _E(
        "template_param_default_changed",
        _A,
        impact="A default template argument changed in the header, for example `template <class T, class U = T>` became `U = int`. No exported symbol depends on it, so built consumers are unaffected. In recompiled source a name such as `Box<char>` now means a different type, which fails to compile or silently changes meaning.",
        description_template="Template '{name}' default template argument changed ({detail}). No exported instantiation carries it; consumer source that names the template with the default may now refer to a different type or value.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
]
