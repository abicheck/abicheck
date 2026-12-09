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

"""Symbol-declaration fact entries for the registry (ADR-063 D7, Phase 5)
-- every ``FactDefinition`` whose owner is ``Function``, ``Variable`` or
``Param``. See ``fact_registry_entries_types.py`` for the split's own
rationale."""

from __future__ import annotations

from typing import Any

from .fact_registry_schema import FactDefinition, FactLifecycle

__all__ = ["SYMBOL_FACTS"]

_E = FactDefinition

#: Shared by ``Function.deprecated`` and ``Variable.deprecated``.
_DEPRECATED_DECLARATION: dict[str, Any] = dict(
    field="deprecated",
    value_type="str | None",
    producing_backends=("castxml", "clang"),
    persisted=True,
    identity_relevant=False,
    comparable=True,
    suppressible=False,
    reportable=True,
    lifecycle=FactLifecycle.CONSUMED,
    consumed_by=("abicheck.model.semantic_ir_declaration_facts:declaration_inputs",),
    notes=(
        "[[deprecated]] message string. Case (a): None is a real "
        'value here ("not deprecated"), so availability is carried '
        "by the stale 'clang_deprecation' fact family (model.snapshot_reliability) -- whose "
        "False marks a pre-v19 clang snapshot's blanket None as a "
        "placeholder -- not by the value. Shares that flag with "
        "every other surface kind's own `deprecated` and with "
        "EnumType.is_scoped."
    ),
)

SYMBOL_FACTS: list[FactDefinition] = [
    _E(
        owner="Param",
        field="is_va_list",
        value_type="bool",
        producing_backends=("clang", "gcc-experimental"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.CONSUMED,
        consumed_by=(
            "abicheck.model.semantic_ir_function_signature:_signature_inputs",
        ),
        notes=(
            "CastXML writes the Fact sibling directly. Header producers recognize the builtin through "
            "type identity or typedef evidence. Older dumps can lack this fact."
        ),
    ),
    _E(
        owner="DwarfVariableSignature",
        field="alignment_bits",
        value_type="int | None",
        producing_backends=("dwarf",),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=False,
        lifecycle=FactLifecycle.PERSISTED,
        notes="Supplies Variable.alignment_bits_fact at binary depth.",
    ),
    _E(
        owner="DwarfVariableSignature",
        field="type_abi",
        value_type="AbiFundamental",
        producing_backends=("dwarf",),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=False,
        lifecycle=FactLifecycle.PERSISTED,
        notes="Supplies Variable.type_abi_fact at binary depth.",
    ),
    # ── Phase 5's fourth batch: Variable's own case-(b) fields ─────────
    _E(
        owner="Variable",
        field="type_abi",
        value_type="AbiFundamental",
        producing_backends=("castxml", "clang", "dwarf"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.CONSUMED,
        consumed_by=("abicheck.compare.abi_equivalent_retype:_variable_retype",),
        notes=(
            "Schema v69: the ABI fact (size, alignment, register class) of a "
            "fundamental type. abi_equivalent_retype reads it: a retype between "
            "ABI-equal slots is a source-level change, not a break. Absent for "
            "non-fundamental types."
        ),
    ),
    _E(
        owner="Variable",
        field="source_header",
        value_type="str | None",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "Provenance: defining header. Unlike "
            "RecordType.source_header_fact/EnumType.source_header_fact, "
            "dwarf/pdb are NOT producers here: dwarf_snapshot.py "
            "constructs every Variable without source_location (its "
            "RecordType/EnumType construction sites do set it), and no "
            "pdb module constructs a Variable at all, so "
            "apply_provenance()/tag_provenance() never has anything to "
            "derive source_header from on a debug-only snapshot -- the "
            "fact stays NOT_COLLECTED there (Codex review, PR #982)."
        ),
    ),
    _E(
        owner="Variable",
        field="alignment_bits",
        value_type="int | None",
        # castxml constructs the Fact sibling (alignment_bits_fact, PARTIAL
        # where a specifier can apply) and never this literal keyword; the
        # bridge copies the value (backend_capability_rows.py).
        producing_backends=("clang",),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "Declared alignment in bits (explicit alignas/"
            "__attribute__((aligned)), else the type's natural "
            "alignment when a dumper can resolve it). None already "
            "unambiguously means 'not captured' — a plain case (b) "
            "conversion."
        ),
    ),
    _E(
        owner="Variable",
        field="elf_binding",
        value_type="SymbolBinding | None",
        producing_backends=("castxml", "clang", "elf"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "ELF symbol linkage (st_info.bind), populated from "
            ".dynsym by dumper_elf_symbols._populate_elf_visibility -- "
            "a post-construction attribute assignment site kept in "
            "sync with elf_binding_fact explicitly (Codex-review-style "
            "mutation trap, same shape as tu_merge.py's/provenance.py's "
            "own fixes). Lists 'castxml'/'clang' alongside 'elf' since "
            "either header-backend-driven snapshot ends up carrying "
            "this fact once the elf pass runs, mirroring source_header/"
            "elf_visibility's own OTHER_LAYER convention. The decoded "
            "Fact[...].value is reconstructed as a real SymbolBinding "
            "member (storage/fact_codec.py's decode_variable_facts), "
            "not left as a bare JSON string, since existing readers "
            "(diff_symbols.py, diff_platform.py) unconditionally access "
            "'.value' on it."
        ),
    ),
    # ── Phase 5's fifth batch: Function's own ten case-(b) fields ──────
    _E(
        owner="Function",
        field="return_type_abi",
        value_type="AbiFundamental",
        producing_backends=("castxml", "clang", "dwarf"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.CONSUMED,
        consumed_by=("abicheck.compare.abi_equivalent_retype:_function_retype",),
        notes=(
            "Schema v69: the ABI fact (size, alignment, register class) of a "
            "fundamental type. abi_equivalent_retype reads it: a retype between "
            "ABI-equal slots is a source-level change, not a break. Absent for "
            "non-fundamental types."
        ),
    ),
    _E(
        owner="Function",
        field="contract_attributes",
        value_type="list[str] | None",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "Semantic contract attributes (nonnull, noreturn, format, "
            "alloc_size, malloc, returns_nonnull, warn_unused_result, "
            "sentinel, ...), normalized spellings. None already "
            "unambiguously means 'not captured' -- a plain case (b) "
            "conversion. dumper_hybrid.py's merge backfill and "
            "tu_merge.py's trivial-redeclaration merge both route "
            "their contract_attributes update through "
            "replace_with_fact_sync (not raw dataclasses.replace()) "
            "so this sibling cannot go stale (Codex-review-style "
            "mutation trap, same shape as elf_binding_fact's own fix)."
        ),
    ),
    _E(
        owner="Function",
        field="is_explicit",
        value_type="bool | None",
        producing_backends=("castxml", "clang", "dwarf"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "explicit specifier on constructors/conversion operators. "
            "Tri-state like RecordType.is_final -- None already "
            "unambiguously means 'not captured'. Plain case (b) "
            "conversion. dwarf_snapshot.py reads DW_AT_explicit and "
            "passes a real bool too, so DWARF is a genuine producer "
            "(Codex review, fresh evidence)."
        ),
    ),
    _E(
        owner="Function",
        field="is_hidden_friend",
        value_type="bool | None",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes="Hidden-friend marker. Same shape as is_explicit -- plain case (b) conversion.",
    ),
    _E(
        owner="Function",
        field="is_variadic",
        value_type="bool | None",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes="C ellipsis (...) marker. Same shape as is_explicit -- plain case (b) conversion.",
    ),
    _E(
        owner="Function",
        field="is_override",
        value_type="bool | None",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "Explicit C++11 override specifier. Same shape as "
            "is_explicit -- plain case (b) conversion. "
            "dumper_hybrid.py's own castxml/clang backfill for this "
            "field routes through replace_with_fact_sync (Codex-"
            "review-style mutation trap fix, see contract_attributes's "
            "own note)."
        ),
    ),
    _E(
        owner="Function",
        field="constexpr_function",
        value_type="bool",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.CONSUMED,
        consumed_by=("abicheck.compare.function_constexpr:constexpr_removals",),
        notes="Explicit non-immediate function in the Clang AST, also available through the CastXML semantics join.",
    ),
    _E(
        owner="Function",
        field="is_inline",
        value_type="bool",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.CONSUMED,
        consumed_by=(
            "abicheck.model.semantic_ir_function_signature:_signature_inputs",
        ),
        notes=(
            "Inline linkage of a declaration. Case (a): guarded by the "
            "stale 'inline' fact family (model.snapshot_reliability), so the "
            "omitted-sentinel and Fact[bool] sibling carry availability; False "
            "is a real answer, not a placeholder. Both header backends produce it "
            "(extract/headers/clang/inline_semantics.py and castxml's inline "
            "attribute); the semantic signature reads the bridged value, which "
            "the bridge keeps equal to the fact."
        ),
    ),
    _E(
        owner="Function",
        field="is_noexcept",
        value_type="bool",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.CONSUMED,
        consumed_by=(
            "abicheck.model.semantic_ir_function_signature:_signature_inputs",
        ),
        notes=(
            "The function's own noexcept exception specification. castxml writes "
            "none: its backend reads it from the clang AST of the same header "
            "(extract/headers/castxml/clang_semantics_join.py), and a function in "
            "a header that spells one the join did not read is NOT_COLLECTED. "
            "Persisted as the stored bool plus the abicheck.noexcept_unobserved "
            "extension fact (storage/extension_facts.py), never a per-function "
            "key; the noexcept detector declines a NOT_COLLECTED side."
        ),
    ),
    _E(
        owner="Function",
        field="is_compiler_generated",
        value_type="bool | None",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "CastXML reads its artificial attribute. Clang recognizes synthesized "
            "equality declarations, including deleted defaulted hidden friends "
            "retained by the AST walk. Other implicit declarations are omitted."
        ),
    ),
    _E(
        owner="Function",
        field="hidden_friend_owner",
        value_type="str | None",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "Qualified name of the class whose body declares this "
            "friend. Same shape as is_explicit -- plain case (b) "
            "conversion."
        ),
    ),
    _E(
        owner="Function",
        field="elf_binding",
        value_type="SymbolBinding | None",
        producing_backends=("castxml", "clang", "elf"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "ELF symbol linkage (st_info.bind), mirroring "
            "Variable.elf_binding_fact exactly -- populated from "
            ".dynsym by dumper_elf_symbols._populate_elf_visibility, "
            "a post-construction attribute assignment site kept in "
            "sync with elf_binding_fact explicitly. The decoded "
            "Fact[...].value is reconstructed as a real SymbolBinding "
            "member (storage/fact_codec.py's decode_function_facts), "
            "not left as a bare JSON string, since existing readers "
            "unconditionally access '.value' on it."
        ),
    ),
    _E(
        owner="Function",
        field="exception_spec",
        value_type="str | None",
        producing_backends=("castxml", "clang", "gcc-experimental"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "Dynamic exception specification spelling. Same shape as "
            "is_explicit -- plain case (b) conversion."
        ),
    ),
    _E(
        owner="Function",
        field="source_header",
        value_type="str | None",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "Provenance: defining header. Unlike "
            "RecordType.source_header_fact/EnumType.source_header_fact, "
            "dwarf/pdb are NOT producers here: dwarf_snapshot.py "
            "constructs every Function without source_location, and no "
            "pdb module constructs a Function at all, so "
            "apply_provenance()/tag_provenance() never has anything to "
            "derive source_header from on a debug-only snapshot -- the "
            "fact stays NOT_COLLECTED there (Codex review, PR #982)."
        ),
    ),
    _E(owner="Function", **_DEPRECATED_DECLARATION),
    _E(
        owner="Variable",
        field="explicit_instantiation",
        value_type="ExplicitInstantiation",
        producing_backends=("clang",),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=False,
        lifecycle=FactLifecycle.CONSUMED,
        consumed_by=(
            "abicheck.compare.template_instance_absence:_declared_explicitly",
        ),
        notes=(
            "Schema v65, no legacy sibling: how the header declared a variable "
            "instance -- an explicit instantiation declaration/definition or an "
            "explicit specialization, or ABSENT (implicit). Read from the clang text "
            "AST (extract/headers/clang/explicit_instantiation.py); castxml never sets "
            "it. Only a PRESENT explicit value makes an absent old instance a "
            "removed declaration; any other status keeps the implicit-instance path."
        ),
    ),
    _E(owner="Variable", **_DEPRECATED_DECLARATION),
    _E(
        owner="Param",
        field="is_restrict",
        value_type="bool",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.CONSUMED,
        consumed_by=(
            "abicheck.model.semantic_ir_function_signature:_signature_inputs",
        ),
        notes=(
            "Whether the parameter is a restrict-qualified pointer. Case "
            "(a): a plain bool whose False cannot distinguish "
            '"not restrict" from "never determined" -- a pre-v22 clang '
            "snapshot reported False for every parameter, which "
            "the stale 'clang_restrict' fact family (model.snapshot_reliability) is what marks."
        ),
    ),
    _E(
        owner="Param",
        field="type_abi",
        value_type="AbiFundamental",
        producing_backends=("castxml", "clang", "dwarf"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.CONSUMED,
        consumed_by=("abicheck.compare.abi_equivalent_retype:_params_retyped_only",),
        notes=(
            "Schema v69: the ABI fact (size, alignment, register class) of a "
            "fundamental type. abi_equivalent_retype reads it: a retype between "
            "ABI-equal slots is a source-level change, not a break. Absent for "
            "non-fundamental types."
        ),
    ),
    _E(
        owner="Param",
        field="kind",
        value_type="ParamKind",
        producing_backends=("castxml", "clang", "dwarf"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.CONSUMED,
        consumed_by=("abicheck.model.semantic_ir_function_signature:_param_kind",),
        notes=(
            "value/pointer/reference/rvalue-reference. Case (a), like "
            "Variable.access below: ParamKind.VALUE is both this field's "
            "resting value and a real answer. dwarf_snapshot.py has always "
            "been a real producer (DW_TAG_reference_type/"
            "DW_TAG_rvalue_reference_type); neither header-AST backend "
            "determined this at all before schema v45, so a pre-v45 "
            "header-derived snapshot's blanket VALUE is a placeholder, "
            "which the stale 'param_kind' fact family (model.snapshot_reliability) marks."
        ),
    ),
    _E(
        owner="Variable",
        field="access",
        value_type="AccessLevel",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.CONSUMED,
        consumed_by=(
            "abicheck.model.semantic_ir_declaration_facts:declaration_inputs",
        ),
        notes=(
            "public/protected/private for a static class member. Case (a), "
            "and the one registered fact whose value type is neither a "
            "bool, a number, a string nor a list: AccessLevel.PUBLIC is "
            "both this field's resting value and a real answer, so only "
            "the stale 'castxml_var_access' fact family (model.snapshot_reliability) can mark a "
            "pre-v24 castxml snapshot's blanket PUBLIC as a placeholder; "
            "clang records it since extractor generation 54 (an older "
            "clang snapshot persisted NOT_COLLECTED). "
            "Decoded back into a real AccessLevel member (storage/"
            "fact_codec.decode_variable_facts), the same reconstruction "
            "elf_binding_fact needs."
        ),
    ),
    # ── The three surface facts ``Visibility`` conflated ───────────────
    _E(
        owner="Function",
        field="declared_in_headers",
        value_type="bool",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "(a) of the three facts Visibility conflated: a header this run parsed declares this entity. No legacy scalar sibling -- the legacy value is `visibility`, which model/surface_facts.py's bridge derives all three from when the fields are unset. A producer with no header evidence (DWARF/BTF/CTF, an export-table-only entry, an evidence-depth projection) leaves this unknown, never False. See model/surface_facts.py."
        ),
    ),
    _E(
        owner="Function",
        field="in_public_contract",
        value_type="bool",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "(b) of the three facts Visibility conflated: this declaration belongs to the promised public contract for the run's scope/contract selection. Answered positively by provenance.tag_provenance from a real public-header set, or by a confirmed export; never asserted *negatively* from origin alone, since origin-based exclusion is its own separately-controlled scoping decision. See model/surface_facts.py."
        ),
    ),
    _E(
        owner="Function",
        field="binary_exported",
        value_type="bool",
        producing_backends=("castxml", "clang", "dwarf"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "(c) of the three facts Visibility conflated: the artifact's export table carries a symbol for this entity. Unknown -- not False -- for a header-only dump, which has no export table to have been absent from. See model/surface_facts.py."
        ),
    ),
    _E(
        owner="Variable",
        field="declared_in_headers",
        value_type="bool",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "(a) of the three facts Visibility conflated: a header this run parsed declares this entity. No legacy scalar sibling -- the legacy value is `visibility`, which model/surface_facts.py's bridge derives all three from when the fields are unset. A producer with no header evidence (DWARF/BTF/CTF, an export-table-only entry, an evidence-depth projection) leaves this unknown, never False. See model/surface_facts.py."
        ),
    ),
    _E(
        owner="Variable",
        field="in_public_contract",
        value_type="bool",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "(b) of the three facts Visibility conflated: this declaration belongs to the promised public contract for the run's scope/contract selection. Answered positively by provenance.tag_provenance from a real public-header set, or by a confirmed export; never asserted *negatively* from origin alone, since origin-based exclusion is its own separately-controlled scoping decision. See model/surface_facts.py."
        ),
    ),
    _E(
        owner="Variable",
        field="binary_exported",
        value_type="bool",
        producing_backends=("castxml", "clang", "dwarf"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "(c) of the three facts Visibility conflated: the artifact's export table carries a symbol for this entity. Unknown -- not False -- for a header-only dump, which has no export table to have been absent from. See model/surface_facts.py."
        ),
    ),
    _E(
        owner="Function",
        field="ownership",
        value_type="EntityOwnership",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=False,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "Owner/contract/rule id from the declaring file, stamped once by extract.ownership_stamp after the parse (so both header backends, identically) and persisted as model.extraction_scope's interned table. No legacy scalar sibling; unset is unclassified (a pre-v52 snapshot), never a guessed owner. Read only through model.extraction_scope.ownership_of."
        ),
    ),
    _E(
        owner="Variable",
        field="ownership",
        value_type="EntityOwnership",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=False,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.PERSISTED,
        notes=(
            "Owner/contract/rule id from the declaring file, stamped once by extract.ownership_stamp after the parse (so both header backends, identically) and persisted as model.extraction_scope's interned table. No legacy scalar sibling; unset is unclassified (a pre-v52 snapshot), never a guessed owner. Read only through model.extraction_scope.ownership_of."
        ),
    ),
    _E(
        owner="Function",
        field="return_type_identities",
        value_type="tuple[str, ...]",
        producing_backends=("castxml",),
        persisted=True,
        identity_relevant=False,
        comparable=False,
        suppressible=False,
        reportable=False,
        lifecycle=FactLifecycle.CONSUMED,
        consumed_by=(
            "abicheck.policy.captured_type_identities:captured_identity_seeds",
        ),
        notes=(
            "Schema v54: the exact qualified names of the records/enums the header backend resolved this type slot to, through pointer/reference/cv/array/typedef layers -- the slot's own spelling is the bare source text and cannot say which of two same-leaf records it names. castxml only: clang's JSON qualType carries no declaration reference, so a clang/DWARF/pre-v54 slot is NOT_COLLECTED. Only PRESENT feeds the exact public-surface walk (policy/captured_type_identities.present_identities)."
        ),
    ),
    _E(
        owner="Function",
        field="return_by_value",
        value_type="bool",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=False,
        suppressible=False,
        reportable=False,
        lifecycle=FactLifecycle.CONSUMED,
        consumed_by=(
            "abicheck.compare.record_return_convention:returned_by_value_records",
        ),
        notes=(
            "Schema v70: whether the return type is a record passed by value, read from the declared type (castxml's type graph; clang's desugared return QualType resolved through the TU's record/enum declarations). A pointer or reference return is False; an unresolved or template-instance return is unset. Only a PRESENT True feeds the SysV return-convention gate (STRUCT_RETURN_CONVENTION_CHANGED)."
        ),
    ),
    _E(
        owner="Param",
        field="trivial_for_calls",
        value_type="bool",
        producing_backends=("castxml", "clang"),
        persisted=True,
        identity_relevant=False,
        comparable=True,
        suppressible=False,
        reportable=True,
        lifecycle=FactLifecycle.CONSUMED,
        consumed_by=(
            "abicheck.compare.value_parameter_convention:value_parameter_changes",
        ),
        notes="Schema v71. Clang classification of an identified record passed by value.",
    ),
    _E(
        owner="Param",
        field="type_identities",
        value_type="tuple[str, ...]",
        producing_backends=("castxml",),
        persisted=True,
        identity_relevant=False,
        comparable=False,
        suppressible=False,
        reportable=False,
        lifecycle=FactLifecycle.CONSUMED,
        consumed_by=(
            "abicheck.policy.captured_type_identities:captured_identity_seeds",
        ),
        notes=(
            "Schema v54: the exact qualified names of the records/enums the header backend resolved this type slot to, through pointer/reference/cv/array/typedef layers -- the slot's own spelling is the bare source text and cannot say which of two same-leaf records it names. castxml only: clang's JSON qualType carries no declaration reference, so a clang/DWARF/pre-v54 slot is NOT_COLLECTED. Only PRESENT feeds the exact public-surface walk (policy/captured_type_identities.present_identities)."
        ),
    ),
    _E(
        owner="Variable",
        field="type_identities",
        value_type="tuple[str, ...]",
        producing_backends=("castxml",),
        persisted=True,
        identity_relevant=False,
        comparable=False,
        suppressible=False,
        reportable=False,
        lifecycle=FactLifecycle.CONSUMED,
        consumed_by=(
            "abicheck.policy.captured_type_identities:captured_identity_seeds",
        ),
        notes=(
            "Schema v54: the exact qualified names of the records/enums the header backend resolved this type slot to, through pointer/reference/cv/array/typedef layers -- the slot's own spelling is the bare source text and cannot say which of two same-leaf records it names. castxml only: clang's JSON qualType carries no declaration reference, so a clang/DWARF/pre-v54 slot is NOT_COLLECTED. Only PRESENT feeds the exact public-surface walk (policy/captured_type_identities.present_identities)."
        ),
    ),
]
