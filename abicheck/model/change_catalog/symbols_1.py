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


"""Ordinal part 1 of ``symbols.py``'s entry list -- not a separate owner.

``symbols.py`` remains the taxonomy and the single public name
(``SYMBOLS_ENTRIES``); see its docstring for this taxonomy's scope, its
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

from .observability import Language, ObservabilityCondition, Platform, observable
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

_OBS_B = observable(("B",))
_OBS_BH = observable(
    ("B", "H"),
    rationale="declared in the public header and present in the export table",
)
_OBS_H = observable(
    ("B", "H"), rationale="declaration-only fact: visible in the public header"
)
#: An access level: the header declares it and DWARF carries it as DW_AT_accessibility.
_OBS_H_OR_D = observable(
    ("B", "H"),
    ("B", "D"),
    rationale="access level: the public header declares it, DWARF carries it as DW_AT_accessibility",
)
#: Mach-O has no ``*_elf_only`` variant at binary evidence: the export trie
#: alone names the removed or hidden function, so the base kind is observed
#: at {B} there (recorded by the macOS integration lane, _OBSERVED_ON_MACHO).
_MACHO = ObservabilityCondition(platform=frozenset({Platform.MACHO}))
_ELF_PE = ObservabilityCondition(platform=frozenset({Platform.ELF, Platform.PE}))
_OBS_B_MACHO = observable(("B",), condition=_MACHO)
_ELF = ObservabilityCondition(platform=frozenset({Platform.ELF}))
_PE = ObservabilityCondition(platform=frozenset({Platform.PE}))
#: A C++ parameter change alters the mangled name, so the export table alone
#: carries it; a C parameter change leaves the symbol unchanged and needs
#: DWARF or the header (test_pr_tier_cell[func_param_type_change-*]).
_LANG_CXX = ObservabilityCondition(language=frozenset({Language.CXX}))
_LANG_C = ObservabilityCondition(language=frozenset({Language.C}))
_OBS_DH = observable(
    ("B", "D"),
    ("B", "H"),
    rationale="layout or type fact: DWARF and the public header both carry it",
)
#: A deleted member: only the DWARF DIE carries DW_AT_deleted, so the debug info names the
#: deletion while the binary pair shows the removal.
_OBS_D_DELETED = observable(
    ("B", "D"),
    rationale="deleted member: the DWARF DIE carries DW_AT_deleted, which the export table cannot show; without debug info the binary pair reports it as func_removed_elf_only",
)
_OBS_L5 = observable(("B", "H", "BD", "S", "G"), rationale="needs the source graph (G)")

SYMBOLS_ENTRIES_1: list[ChangeKindMeta] = [
    _E(
        "anon_field_changed",
        _B,
        impact="A member moved into a different anonymous struct or union, the anonymous struct became a union or the reverse, or an anonymous member was removed. Named members reached through it may have moved, so already-built consumers can read or write the wrong bytes. If a named member is gone, source that uses it no longer compiles either.",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "calling_convention_changed",
        _B,
        impact="Caller and callee now disagree on which registers and stack slots carry the arguments and the result, so a call from an already-built consumer passes garbage or crashes.",
        policy_overrides={"plugin_abi": _C},
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "constant_added",
        _C,
        is_addition=True,
        impact="A new public constant appeared. Built consumers are unaffected. Source is affected only if it already declares the same name in the same scope.",
        description_template="New header constant: {name}",
        entity=_ENT.VARIABLE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.ADDED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "constant_changed",
        _A,
        impact="The value of a public constant changed. Consumers usually have the old value compiled in and keep using it until they are recompiled, so they can disagree with the library. A consumer that reads the constant through an exported symbol sees the new value at load time. A constexpr variable that is only const now keeps its value, and a constant expression that reads it no longer compiles.",
        description_template="Header constant value changed: {name} ({old} → {new})",
        entity=_ENT.VARIABLE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "constant_removed",
        _A,
        impact="A public constant was removed, so source that names it no longer compiles. Built consumers usually have the value compiled in and keep working. If the constant had an exported symbol that a consumer links to, its removal is a load-time failure for that consumer.",
        description_template="Header constant removed: {name}",
        entity=_ENT.VARIABLE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "ctor_explicit_added",
        _A,
        impact="A constructor or conversion operator gained the `explicit` "
        "specifier. Source code that relied on implicit conversion "
        "(copy-initialization like `Foo f = 42;`, pass-by-value at a "
        "call site, or return-by-implicit-conversion) no longer "
        "compiles. The mangled name is unchanged so binaries keep "
        "running, but recompilation against the new header fails.",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "ctor_explicit_removed",
        _R,
        impact="A constructor or conversion operator lost the `explicit` "
        "specifier. Existing code keeps compiling, but implicit "
        "conversion paths that previously did not consider this "
        "function now do, potentially selecting a different overload "
        "than before and causing silent behavioral drift.",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "ctor_overload_ambiguity_risk",
        _R,
        impact="A class gained a second (or later) non-explicit, single-"
        "argument constructor. Any call site whose argument type is "
        "implicitly convertible to more than one of the class's "
        "converting constructors becomes ambiguous — it either stops "
        "compiling or silently resolves to a different constructor "
        "than before. This cannot be proven from a header/binary "
        "snapshot alone (it depends on actual call-site argument "
        "types), so it is reported as a risk to review, not a "
        "certain break.",
        description_template="Class '{name}' gained a 2nd+ non-explicit converting constructor: {new}",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "field_access_changed",
        _A,
        impact="Field access level narrowed; old code accessing it won't compile.",
        policy_overrides={"sdk_vendor": _C},
        description_template="Field access level narrowed: {name}::{detail} ({old} → {new})",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H_OR_D,),
    ),
    _E(
        "func_added",
        _C,
        is_addition=True,
        impact="New function available; existing binaries are unaffected.",
        description_template="New public function: {new}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.ADDED,
        observable_at=(_OBS_B,),
    ),
    _E(
        "func_became_inline",
        _R,
        observable_at=(_OBS_H,),
        impact="A function gained the inline attribute. Becoming inline "
        "does not by itself break anyone: an "
        "already-linked caller still binds while the library keeps exporting "
        "the symbol, and a recompiled caller that odr-uses the function either "
        "sees its definition in the header or resolves the call against that "
        "same export. What breaks callers is the export disappearing once "
        "nothing forces an out-of-line definition (or a C99 `inline` "
        "definition leaving no external one), and that is its own finding "
        "(`func_removed`, `func_visibility_changed`) wherever the export table "
        "is in evidence. What remains is a risk: rebuilt callers carry their "
        "own copy of the body, so a later change to it reaches only rebuilt "
        "code, and a vague-linkage copy in a consumer can take precedence over "
        "the library's.",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "func_contract_attribute_added",
        _R,
        impact="The function gained a semantic contract attribute (nonnull, "
        "noreturn, format, alloc_size, malloc, returns_nonnull, const, pure, "
        "warn_unused_result, sentinel, ...). The compiler now optimizes "
        "callers and the callee under the new contract — e.g. a NULL "
        "argument that used to be handled becomes undefined behaviour, "
        "or code after a call is deleted as unreachable. One that gained "
        "`unavailable` or `error` is a source break instead: built callers "
        "keep working, but a caller no longer compiles.",
        description_template="Contract attribute added to {name}: {detail}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "func_contract_attribute_removed",
        _R,
        impact="The function lost a semantic contract attribute callers may "
        "rely on (e.g. returns_nonnull dropped means callers that "
        "skipped NULL checks are now wrong; noreturn dropped means the "
        "function can return into code compiled as unreachable; const or "
        "pure dropped means a caller may reuse an earlier result). A "
        "function that only lost `unavailable` can be called again, which "
        "is compatible.",
        description_template="Contract attribute removed from {name}: {detail}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "func_deleted",
        _B,
        impact="The function is now `= delete`, so source that calls it no longer compiles. If the library exported it before, already-linked consumers also fail to resolve the symbol.",
        description_template="Function explicitly deleted (= delete): {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "func_deleted_dwarf",
        _B,
        impact="Function marked as deleted (= delete) detected via DWARF debug info. "
        "The function was previously callable; callers will fail to link.",
        description_template="Function explicitly deleted (= delete): {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
        observable_at=(_OBS_D_DELETED,),
    ),
    _E(
        "func_deprecated_added",
        _C,
        impact="Callers now get a deprecation warning. Built consumers are unaffected. A consumer that builds with warnings as errors (-Werror=deprecated-declarations) stops compiling.",
        description_template="Function marked deprecated: {name} ({detail})",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "func_deprecated_removed",
        _C,
        impact="Function's [[deprecated]] marker was removed; the compiler "
        "warning stops, with no effect on the function's ABI.",
        description_template="Function no longer marked deprecated: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "func_exception_spec_changed",
        _R,
        impact="The function's dynamic exception specification (throw(...)) "
        "changed in a way the noexcept kinds do not cover. Old callers "
        "compiled against the previous specification may have exception "
        "tables and unwind assumptions that no longer match; a "
        "violated specification calls std::unexpected/std::terminate.",
        description_template="Exception specification changed: {name} ({old} → {new})",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "func_language_linkage_changed",
        _B,
        impact='Language linkage changed (extern "C" ↔ C++), so callers built with '
        "the new header reference another symbol. Old binaries fail once the "
        "library no longer exports the old name; while it still does, only new "
        "builds can fail to link.",
        description_template="Language linkage changed: {name} ({old} → {new})",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_BH,),
    ),
    _E(
        "func_likely_renamed",
        _B,
        impact="Function likely renamed (binary fingerprint match: identical code size and hash, "
        "different symbol name). Old binaries reference the old name and will fail to "
        "resolve at load time. This is a heuristic signal — verify the rename is intentional.",
        description_template="Function likely renamed: {old} → {new} (size={detail}B, confidence={name}%)",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_B,),
    ),
    _E(
        "func_lost_inline",
        _C,
        impact="The function is no longer inline. Already-linked consumers are unaffected as long as its signature is unchanged. If its definition stays in a public header, every source file that includes it now emits its own external definition, and linking them together fails with duplicate symbols; a static or unnamed-namespace function is not affected.",
        description_template="Function lost inline attribute: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "func_noexcept_added",
        _C,
        impact="The function promises not to throw. Its own symbol name does not change, so built consumers and direct calls keep working. Since C++17 `noexcept` is part of the function's type, so a template instantiated on the type of a pointer to it gets a different mangled name after a rebuild.",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "func_noexcept_removed",
        _R,
        impact="`noexcept` removed from a function. Old binaries keep resolving the symbol, so this is not a binary break — but since C++17 `noexcept` is part of the function *type*, so it is encoded in function-pointer and template-argument mangling: consumers that form a `void(*)() noexcept` pointer or pass the function as a non-type template argument no longer compile, and code relying on the guarantee can hit `std::terminate`. KDE's C++ binary-compatibility policy treats removing `noexcept` as a change to avoid unless it was `noexcept(false)`.",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "func_override_specifier_added",
        _C,
        impact="A virtual method gained the explicit `override` specifier. "
        "Purely a compiler self-check on the declaration; the method's "
        "signature and ABI are unchanged.",
        description_template="Method gained `override` specifier: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "func_override_specifier_removed",
        _R,
        impact="A virtual method lost the explicit `override` specifier while "
        "remaining virtual. The signature may be unchanged (informational "
        "only), but this can also be the visible symptom of the base "
        "declaration it used to override having changed or disappeared "
        "elsewhere — worth a quick check even though this fact alone "
        "does not prove a break.",
        description_template="Method lost `override` specifier: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "func_params_changed",
        _B,
        impact="Callers push arguments with the old layout; callee reads wrong data from stack/registers.",
        description_template="Parameters changed: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(
            observable(
                ("B", "D"),
                ("B", "H"),
                rationale="a C parameter change keeps the symbol: DWARF or the header carries it",
                condition=_LANG_C,
            ),
            observable(("B",), condition=_LANG_CXX),
        ),
    ),
    _E(
        "func_removed",
        _B,
        impact="Already-built consumers that use this function fail to load, or crash at the first call when binding is lazy, because the symbol is gone. Rebuilding does not help while the source still calls it.",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
        observable_at=(
            observable(
                ("B", "D"),
                ("B", "H"),
                rationale="layout or type fact: DWARF and the public header both carry it",
                condition=_ELF_PE,
            ),
            _OBS_B_MACHO,
        ),
    ),
    _E(
        "func_return_changed",
        _B,
        impact="Callers expect the old return type layout in registers/stack; misinterpretation causes data corruption.",
        description_template="Return type changed: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "func_variadic_added",
        _B,
        impact="The function gained a trailing C ellipsis (...). Variadic and "
        "non-variadic calls use different conventions on common ABIs "
        "(SysV x86-64 callers must set %al to the vector-register "
        "count; Apple AArch64 passes variadic args on the stack), so "
        "old callers invoke it with the wrong convention.",
        description_template="Function became variadic: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "func_variadic_removed",
        _B,
        impact="The function lost its trailing C ellipsis (...). Callers that "
        "passed extra arguments now invoke a mismatched signature, and "
        "on ABIs with distinct variadic conventions the call sequence "
        "itself differs.",
        description_template="Function no longer variadic: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "func_virtual_added",
        _B,
        impact="Vtable layout changes; old binaries call wrong virtual function slot, leading to crashes or wrong behavior.",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "func_virtual_removed",
        _B,
        impact="Vtable entry removed; old binaries that dispatch through the vtable call the wrong slot.",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "func_visibility_changed",
        _B,
        impact="Symbol hidden from dynamic linking; old binaries can't find it at load time.",
        description_template="Function visibility changed to hidden: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(
            # ELF carries the visibility bits in st_other of the symbol table.
            observable(("B",), condition=_ELF),
            observable(
                ("B", "H"),
                rationale="declared in the public header and present in the export table",
                condition=_PE,
            ),
            _OBS_B_MACHO,
        ),
    ),
    _E(
        "var_visibility_changed",
        _B,
        impact="Data symbol no longer exported for dynamic linking while its "
        "declaration remains; an already-linked consumer that resolves "
        "it fails at load time, and nothing in the headers signals it.",
        description_template="Variable no longer exported by the binary: {name}",
        entity=_ENT.VARIABLE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "func_export_added",
        _C,
        is_addition=True,
        observable_at=(_OBS_DH,),
        impact="An already-declared function gained a binary export -- a "
        "version script, visibility attribute or link-map change now "
        "emits a dynamic symbol for a declaration that was already "
        "promised. Pure addition: every consumer that could bind "
        "before still can, and one that could not now can. Reported "
        "rather than dropped because the declaration is present on "
        "both sides, so the pair matches and no added-symbol path "
        "sees it -- leaving the run silent about a real, observed "
        "change to the export table.",
        description_template="Function now exported by the binary: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.ADDED,
    ),
    _E(
        "var_export_added",
        _C,
        is_addition=True,
        observable_at=(_OBS_DH,),
        impact="Data symbol gained a binary export while its declaration was "
        "already present; the `func_export_added` counterpart for data "
        "symbols. Pure addition, and reported for the same reason: a "
        "matched pair reaches no added-symbol path.",
        description_template="Variable now exported by the binary: {name}",
        entity=_ENT.VARIABLE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.ADDED,
    ),
    _E(
        "hidden_friend_added",
        _C,
        is_addition=True,
        impact="A new in-class `friend` declaration was added. Pure "
        "addition: existing code keeps compiling, no symbol "
        "disappears, and the new operator/function only "
        "participates in overload resolution at call sites that "
        "trigger ADL on one of its argument types.",
        description_template="Hidden friend declaration added: {new}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.ADDED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "hidden_friend_removed",
        _A,
        impact="An in-class `friend` declaration (a 'hidden friend' — "
        "findable only via ADL on one of its argument types) was "
        "removed. Inline hidden friends never receive an external "
        "symbol, so the break is invisible at the binary layer, but "
        "every consumer that wrote `a + b` (or any other ADL-driven "
        "call site) fails to compile against the new headers. When "
        "the friend was also defined out-of-line, removal "
        "additionally surfaces as FUNC_REMOVED at link time.",
        description_template="Hidden friend declaration removed: {old}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "internal_symbol_required_by_public_api",
        _B,
        impact="An internal-namespaced decl (e.g. ::detail::, ::impl::, "
        "::internal::) that already changed in an artifact-proven "
        "breaking way (e.g. func_removed) is called or referenced from "
        "a public entry point over the optional L5 source/call graph "
        "(--sources/--build-info/--header-graph). Although the symbol "
        "is conceptually internal, it is part of the effective public "
        "ABI: an application built against the old public entry point "
        "can fail to resolve it at load time. Call-graph analogue of "
        "INTERNAL_TYPE_LEAKS_VIA_PUBLIC_API, for "
        "the pure-call shape that walk's layout-only reachability model "
        "cannot see (no field/base/signature evidence, only a call "
        "edge).",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        entity_from_field="entity_discriminator",  # var_removed -> variable
        operation=_OP.MODIFIED,
        observable_at=(_OBS_L5,),
    ),
    _E(
        "method_access_changed",
        _A,
        impact="Method access level narrowed (e.g. public→private); old code calling it won't compile.",
        policy_overrides={"sdk_vendor": _C},
        description_template="Method access level narrowed: {name} ({old} → {new})",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "param_became_va_list",
        _C,
        impact="The parameter is now a `va_list`, whose representation depends on the platform. An already-built caller that passes anything else has its value misread as a variadic argument list.",
        description_template="Parameter became va_list: {name} param {detail}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "param_default_value_changed",
        _C,
        impact="A parameter's default argument value changed; a default "
        "argument is substituted at the *caller's* compile time, so "
        "an already-compiled consumer that omitted the argument "
        "keeps using the old value baked in, while source recompiled "
        "from a call site that omits the argument picks up the new "
        "one.",
        description_template="Parameter default changed: {name} param {detail}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "param_default_value_removed",
        _A,
        impact="A parameter's default argument was removed; source code "
        "that relied on omitting this argument no longer compiles "
        "and must now supply it explicitly. An already-compiled "
        "consumer is unaffected, since the default was already "
        "substituted in at its own compile time.",
        policy_overrides={"sdk_vendor": _C},
        description_template="Parameter default removed: {name} param {detail}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
]
