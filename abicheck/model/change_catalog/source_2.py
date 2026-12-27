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

"""Ordinal part 2 of ``source.py``'s entry list -- not a separate owner.

``source.py`` remains the taxonomy and the single public name
(``SOURCE_ENTRIES``, which appends this slice); see its docstring for the
taxonomy's scope. Split by declaration-order position purely to keep each
file under ADR-061's 800-line ceiling, the same shape as ``platform_{1,2,3}.py``.
"""

from __future__ import annotations

from .observability import ObservabilityCondition, Platform, observable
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
_OBS_BH_TLS = observable(
    ("B", "H"),
    condition=ObservabilityCondition(platform=frozenset({Platform.ELF})),
    rationale="the header spells constinit; the export table carries the initializer",
)
_OBS_L4 = observable(
    ("B", "H", "BD", "S"), rationale="needs the source translation unit (S)"
)
_OBS_B = observable(("B",))
_OBS_L5 = observable(("B", "H", "BD", "S", "G"), rationale="needs the source graph (G)")

SOURCE_ENTRIES_2: list[ChangeKindMeta] = [
    _E(
        "source_surface_dso_mismatch",
        _R,
        impact="The linked L4 source surface carries reachable declarations but its "
        "decl->export linking matched none of the analyzed binary's exported "
        "symbols. The surface almost certainly describes a different or "
        "shared DSO (e.g. one surface folded from every target's sources and "
        "reused across libraries), so any L4/L5 finding attributed to this "
        "binary may be mis-scoped (AC-009). A source-tooling risk, never an "
        "artifact-proven ABI break: relink/rebuild the source surface "
        "per-DSO against this binary's own exports.",
        entity=_ENT.SOURCE,
        contract_subject=_CS.ANALYSIS,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_L4,),
    ),
    _E(
        "source_to_binary_mapping_changed",
        _R,
        impact="A declaration present in both versions now maps to a different "
        "exported binary symbol (or its source↔symbol mapping changed) "
        "without a clear artifact ABI diff. A surface/mapping consistency "
        "risk to investigate, surfaced by comparing source graph summaries.",
        entity=_ENT.SOURCE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "unclassified_surface_change",
        _R,
        impact="The two snapshots differ in a recorded surface fact that no "
        "other finding explains. abicheck cannot say what the "
        "change means, so it is neither a proven break nor a clean "
        "compatible result: review the before/after values. Reported only "
        "when `assurance.unclassified_surface` is enabled.",
        description_template="Unclassified surface change: {symbol} {detail}",
        entity=_ENT.ANALYSIS,
        contract_subject=_CS.ANALYSIS,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_B,),
    ),
    _E(
        "suppression_reachability_unknown",
        _R,
        impact="A suppression rule using `reachability: proven-unreachable-only` "
        "matched this change, but it was not applied because graph "
        "coverage was insufficient to prove the change unreachable from "
        "the public ABI surface — the change stays in the report instead "
        "of being silently hidden by absence-of-evidence. Add "
        "`allow_unknown_reachability: true` to the rule to suppress it "
        "anyway once you have manually confirmed it is safe.",
        entity=_ENT.ANALYSIS,
        contract_subject=_CS.ANALYSIS,
        operation=_OP.MODIFIED,
    ),
    _E(
        "suppression_would_hide_public_break",
        _R,
        impact="A namespace/source_location suppression rule matched this change, "
        "but it was not applied because the change is reachable from the "
        "public ABI surface — suppressing it would hide a real "
        "break rather than internal noise. Review the finding; if the "
        "suppression is intentional even though the symbol is "
        "public-reachable, add `allow_public_break: true` to that rule.",
        entity=_ENT.ANALYSIS,
        contract_subject=_CS.ANALYSIS,
        operation=_OP.MODIFIED,
    ),
    _E(
        "target_dependency_added",
        _R,
        impact="The build now links this library against another target. If that target is a shared library, a deployment without it fails at load time, and its ABI now matters to consumers as well.",
        entity=_ENT.BUILD,
        contract_subject=_CS.DEPENDENCY_EDGE,
        operation=_OP.ADDED,
        observable_at=(_OBS_L5,),
    ),
    _E(
        "template_body_changed",
        _R,
        impact="The implementation of an uninstantiated public template changed. "
        "No binary symbol exists to compare, "
        "so this is invisible to artifact comparison; consumers that "
        "instantiate the template pick up the new body on recompile. A "
        "source-visible risk.",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        entity_from_field="entity_discriminator",
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "undocumented_export_ratio_increased",
        _C,
        impact="A larger share of the exported symbols has no declaration in a public header. Consumers can link to them although nobody promised to keep them.",
        description_template="undocumented-export ratio rose: {old} → {new} (symbols exported without a public header)",
        entity=_ENT.ANALYSIS,
        contract_subject=_CS.ANALYSIS,
        operation=_OP.MODIFIED,
        observable_at=(
            observable(
                ("B", "H"),
                rationale="the ratio counts exports against public-header declarations; a binary alone has no header records to compare with",
            ),
        ),
    ),
    _E(
        "unresolved_export_ratio_increased",
        _C,
        impact="For a larger share of the exports, the supplied headers do not show whether they are public API. Findings on those exports stay undecided. A new class or template whose header was not passed is the usual cause.",
        description_template="unresolved-export ratio rose: {old} → {new} (exports the parsed public headers do not let the contract place)",
        entity=_ENT.ANALYSIS,
        contract_subject=_CS.ANALYSIS,
        operation=_OP.MODIFIED,
        observable_at=(
            observable(
                ("B", "H"),
                rationale="the ratio counts exports against public-header declarations; a binary alone has no header records to compare with",
            ),
        ),
    ),
    _E(
        "uninstantiated_template_removed",
        _A,
        impact="A public template that was never instantiated into a binary symbol "
        "was removed from the headers. Source that instantiates it no longer "
        "compiles; there is no binary footprint, so only source replay sees "
        "it. A source/API break.",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        entity_from_field="entity_discriminator",
        operation=_OP.REMOVED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "unversioned_exported_symbol",
        _R,
        impact="The library defines a symbol-versioning scheme (a version script /"
        " .gnu.version_d table) yet exports this symbol without a version node. "
        "Unversioned exports cannot be evolved compatibly later — consumers bind "
        "to the bare name with no version guarantee, so a future versioned "
        "release silently changes what they resolve to. Add the symbol to the "
        "version script (or hide it if it is not public API). A single-release "
        "hygiene risk, never on its own an artifact-proven ABI break.",
        entity=_ENT.BINARY,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_B_ELF,),
    ),
    _E(
        "using_declaration_removed",
        _A,
        impact="A public header no longer makes a name reachable through a "
        "using-declaration, a using-directive, an inline namespace or, for a "
        "C-linkage declaration, the namespace it stood in: a base-class member (an "
        "inherited constructor, a member of a non-public base, or an overload "
        "the derived class otherwise hides) or an entity of another "
        "namespace. The entity and its symbol still exist, so existing "
        "binaries keep working; source that spells the removed name no longer "
        "compiles, or resolves to another overload. A using-declaration whose "
        "name ordinary lookup still finds is not reported.",
        description_template="Using-declaration removed: {name}",
        entity=_ENT.SOURCE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "module_export_removed",
        _A,
        impact="A named module's primary interface still declares a type, "
        "alias, variable, template or concept but no longer exports it, or "
        "another module exports it now. Source that imports the module and "
        "names the entity no longer compiles; no symbol or layout changes, so "
        "existing binaries keep working.",
        description_template="No longer exported by module {old}: {name}",
        entity=_ENT.SOURCE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "namespace_alias_changed",
        _A,
        impact="A public namespace alias was removed or names another "
        "namespace. Source that qualifies a name with the alias no longer "
        "compiles or refers to a different entity; no symbol changes.",
        description_template="Namespace alias changed: {name} ({old} → {new})",
        entity=_ENT.SOURCE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "base_member_hidden",
        _A,
        impact="A class gained a member whose name hides the overloads its base "
        "declares. Name lookup on the class stops at the class's own "
        "declaration, so a call that used the base overload no longer "
        "compiles, or converts its argument and calls the new member. "
        "Existing binaries keep calling the base function. Add "
        "`using Base::name;` to keep both.",
        description_template="Inherited member hidden: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "deleted_overload_added",
        _A,
        impact="A deleted overload joined an existing overload set. Overload "
        "resolution still selects it, so a call that converted its argument to "
        "another overload is now ill-formed. No symbol changes, and existing "
        "binaries keep working.",
        description_template="Deleted overload added: {name}",
        entity=_ENT.FUNCTION,
        contract_subject=_CS.DECLARATION,
        operation=_OP.ADDED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "enum_underlying_signedness_changed",
        _B,
        impact="An enumeration's fixed underlying type changed between signed "
        "and unsigned at the same size. The object layout and the mangled "
        "names are unchanged, so an existing binary still loads, but the two "
        "sides read a value outside the common range differently: a consumer "
        "that passes -1 as `signed char` gets 255 from a library built with "
        "`unsigned char`. In source, an opaque redeclaration "
        "(`enum class E : signed char;`) no longer compiles.",
        description_template="Enum underlying type changed signedness: {name} ({old} → {new})",
        entity=_ENT.ENUM,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_DH,),
    ),
    _E(
        "tls_constant_initialization_lost",
        _B,
        impact="An extern `thread_local` variable lost `constinit` and is now "
        "dynamically initialized. A caller compiled against the `constinit` "
        "declaration accesses the variable directly and never calls its "
        "initialization function, so in a thread that has not run the "
        "initializer it reads the zero-initialized value.",
        description_template="thread_local variable lost constant initialization: {name}",
        entity=_ENT.VARIABLE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        observable_at=(_OBS_BH_TLS,),
    ),
    _E(
        "public_header_added",
        _C,
        is_addition=True,
        impact="The release installs a public header the old one did not have. No "
        "client of the old release names it.",
        description_template="Public header added: {name}",
        entity=_ENT.SOURCE,
        contract_subject=_CS.BUILD_FACT,
        operation=_OP.ADDED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "public_header_removed",
        _A,
        impact="A public header file is gone. Source that includes it no longer "
        "compiles, even when another header now has its declarations. Built "
        "consumers are unaffected by the file itself.",
        description_template="Public header removed: {name}",
        entity=_ENT.SOURCE,
        contract_subject=_CS.BUILD_FACT,
        operation=_OP.REMOVED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "public_include_removed",
        _A,
        impact="A public header no longer brings another public header of the "
        "library, directly or through a third one. Source that includes only the "
        "first and uses names of the second no longer compiles.",
        description_template="{name} no longer includes {old}",
        entity=_ENT.SOURCE,
        contract_subject=_CS.BUILD_FACT,
        operation=_OP.REMOVED,
        observable_at=(_OBS_H,),
    ),
    _E(
        "foreign_include_removed",
        _R,
        impact="A public header no longer includes a header of another library or "
        "of the language. Source that got those names through it, and does not "
        "include their own header, no longer compiles.",
        description_template="{name} no longer includes {old}",
        entity=_ENT.SOURCE,
        contract_subject=_CS.BUILD_FACT,
        operation=_OP.REMOVED,
        observable_at=(_OBS_H,),
    ),
]
