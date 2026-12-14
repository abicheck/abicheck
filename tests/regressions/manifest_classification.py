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

"""Bug classes about a *classifier* asserting more than its inputs show.

A sibling of `manifest_evidence.py`/`manifest_guards.py`/
`manifest_report.py`/`manifest_tool_surface.py` (see `manifest.py` for what
this registry is and is not). Distinct from `manifest_evidence.py`: those
classes are about a detector reaching for an observation that does not
answer its question. These are about a detector holding the right
observations and then attaching a label those observations do not entail --
most often at a default branch, where the absence of a positive match is
silently reported as the most specific outcome in the vocabulary rather
than as "cannot place".
"""

from __future__ import annotations

from .bug_class_schema import BugClass, KnownGap

__all__ = ["CLASSIFICATION_BUG_CLASSES"]


CLASSIFICATION_BUG_CLASSES: tuple[BugClass, ...] = (
    BugClass(
        id="classification.declaration_existence_as_export_obligation",
        invariant=(
            "That an entity's owner is still *declared* never proves that "
            "losing one of the owner's exported symbols is harmless. Three "
            "separate facts have to hold before an observed export "
            "disappearance may be handed to another detector: the owner "
            "resolves to exactly one declaration (a bare, unqualified name "
            "match is a collision, not a resolution), the declaration is "
            "unchanged on both sides, and the header itself offers the "
            "definition every consumer would otherwise have to bind to. An "
            "already-linked client cannot emit a definition it was never "
            "given, so neither 'the class is still there', nor 'it is a "
            "constructor', nor 'it is a template', nor 'the symbol was "
            "weak' licenses dropping the finding -- each of those was "
            "falsified by a loader running a client built once against OLD "
            "against NEW."
        ),
        fixed_by=(1308,),
        seed_tests=(
            "tests/test_export_owner_resolution.py",
            "tests/test_export_reconciliation_and_obligations.py",
            "tests/test_cross_compiler_fp.py",
        ),
        public_surfaces=("compare -H", "compare --depth binary"),
        axes={
            "owner": (
                "namespaced class",
                "class template specialization",
                "inheriting constructor (CI1/CI2)",
                "same bare name in two namespaces",
                "owner not declared at all",
            ),
            "linkage": ("strong/GLOBAL", "weak/COMDAT"),
            "definition site": (
                "in-class (inline)",
                "out-of-line in the library's own source",
                "explicit/extern instantiation",
            ),
            "lost symbol": ("C1/C2", "D0/D1/D2", "vtable/RTTI", "data export"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "The inline-definition fact is read from the "
                    "declaration's `is_inline`, which is a fact about the "
                    "*declaration's linkage*, not proof that a consumer "
                    "emitted a copy. A snapshot with no header evidence "
                    "reports False and the finding is kept, which is the "
                    "safe direction; but a header that is inline and a "
                    "consumer that nonetheless bound the library's copy "
                    "(an `extern template` on a non-template member, or a "
                    "consumer built against an older, out-of-line header) "
                    "is not distinguishable from the snapshots alone. "
                    "Template specializations are excluded outright for "
                    "exactly this reason; the non-template case rests on "
                    "the declaration."
                ),
                reference="abicheck/compare/export_owner_resolution.py",
            ),
            KnownGap(
                description=(
                    "`itanium_special_member_owner` recovers the owner path "
                    "with template-argument text stripped, so it names the "
                    "primary template and never the specialization. That is "
                    "sufficient here (specializations are never exempt) but "
                    "means no consumer can use it to match a specialization "
                    "against a model type spelled in C++ (`api::Box<int>`); "
                    "doing so needs an Itanium type decoder this repository "
                    "deliberately does not have."
                ),
                reference="abicheck/model/mangled_name.py",
            ),
        ),
    ),
    BugClass(
        id="classification.two_agreeing_sources_read_as_unknown",
        invariant=(
            "A subject that two independent evidence sources jointly place "
            "-- one proving it exists, the other proving it is not in the "
            "declared contract -- is classified, not treated as unknown. "
            "The conservative-unknown rule protects cases where evidence is "
            "*missing*; applying it where both sources answered turns a "
            "provable disposition into permanent noise."
        ),
        fixed_by=(1314,),
        seed_tests=(
            "tests/test_undocumented_export_surface_scope.py",
            # A typedef spelled as its own tag (`typedef struct X {...} X;`)
            # is a second resolution that *agrees* with the record, and was
            # read as a name collision -- the same shape at type level.
            "tests/test_release_member_type_attribution.py",
        ),
        public_surfaces=(
            "compare --scope-public-headers",
            "compare --contract exports",
        ),
        axes={
            "platform": ("elf", "elf-versioned", "macho", "pe"),
            "evidence": (
                "no header provenance",
                "no export table",
                "one side unresolvable",
            ),
            "overlay": ("--no-scope-public-headers", "--public-symbol"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "Reported as twenty-one `exported_object_alignment_"
                    "reduced` rows against Intel MKL internals no header "
                    "declares. `PublicSurface.all_symbols` held only modeled "
                    "declarations, so an export-table-only symbol fell "
                    "outside the surface universe and the conservative-"
                    "unknown fallback kept every finding about it. The fix "
                    "seeds the universe rather than special-casing one "
                    "ChangeKind, so every binary-level kind on such a symbol "
                    "is classified. What is *not* closed: the same "
                    "two-sources-agree shape may exist elsewhere in the "
                    "classifier (type-level reachability has its own "
                    "unknown fallback), and nothing mechanically enumerates "
                    "where a fallback is reached with evidence in hand."
                ),
                reference="abicheck/policy/public_surface_closure.py",
            ),
        ),
    ),
    BugClass(
        id="classification.demotion_applied_beyond_its_justification",
        invariant=(
            "A demotion rule reaches only the cases its own justification "
            "covers. A rule argued for one direction of a change -- churn "
            "on a thing that already existed -- does not silently apply to "
            "the other, where its premise is simply absent: a symbol that "
            "newly appears has no prior state to have churned, and the "
            "evidence that placed it in the classifier's universe at all is "
            "the evidence that it is now reachable. Concretely, a rule "
            "keyed on a *set* answers the direction-appropriate side: a "
            "removal against the side that still had the subject, an "
            "addition against the side that newly has it -- never a union "
            "of both, which for an addition asks nothing at all. A reason "
            "code must also not contradict the evidence it rests on."
        ),
        fixed_by=(1321,),
        seed_tests=(
            "tests/test_undocumented_export_surface_scope.py",
            "tests/test_allocator_replacement_surface.py",
        ),
        public_surfaces=("compare --scope-public-headers",),
        axes={
            "direction": ("added", "removed", "property churn"),
            "entity": ("function", "variable"),
            "visibility": ("elf-only", "declared"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "The sibling class above seeds an export-table-only "
                    "symbol into the surface universe so *property* churn "
                    "on it can be demoted. Two separate follow-ups were "
                    "needed because that demotion also swallowed the "
                    "symbol's removal (caught by the example matrix) and "
                    "then its addition (caught in the field: `Additions: 0` "
                    "and a `PATCH` recommendation for a release whose "
                    "exported surface had genuinely grown). Both were the "
                    "same mistake in two directions, which is why the class "
                    "is stated over the existence axis rather than "
                    "enumerating kinds. What is not mechanized: nothing "
                    "sweeps the classifier for other rules whose "
                    "justification is narrower than their predicate, and a "
                    "kind added to one of the seeded families without being "
                    "placed on the existence axis would not be caught."
                ),
                reference="abicheck/surface.py",
            ),
        ),
    ),
    BugClass(
        id="ownership.std_customization_point_over_runtime_types_read_as_users",
        invariant=(
            "A standard customization-point specialization (std::hash, "
            "std::less, std::char_traits, ...) is the library's only when a "
            "program-defined type appears in its name ([namespace.std]/2). "
            "One over builtins, their pointers, references and "
            "cv-qualifications, or standard types (std::less<const char*>, "
            "std::hash<std::string>) is the implementation's, so its weak "
            "copy coalesces like any other runtime instantiation. A name the "
            "scanner cannot read to its end stays the library's."
        ),
        # Found by the config-matrix edit corpus's weekly tier: rebuild_optimized
        # on cxx_stdlib with -D_GLIBCXX_USE_CXX11_ABI=0 kept a RISK from the weak
        # std::less<const char*>::operator() the -O0 build exported.
        fixed_by=(1989,),
        seed_tests=(
            "tests/test_std_customization_point_owner.py",
            "tests/test_rebuild_toolchain_drift_integration.py",
            "tests/test_toolchain_rebuild_drift.py",
        ),
        # The seed tests call abicheck.checker/dumper directly, not abicheck.service.
        public_surfaces=(),
        axes={
            "argument": ("builtin", "qualified builtin", "std type", "program type"),
            "wrapping": ("bare", "std template", "nested std template"),
            "name_form": ("member", "local static", "guard"),
            "runtime_abi": ("cxx11", "cxx11abi0"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "The origin recorded in a snapshot (elf_metadata, at dump "
                    "time) still attributes a local static of such a "
                    "specialization to the library; closing it changes dumped "
                    "facts and needs an extractor generation."
                ),
                reference="docs/contribute/known-gaps.md",
            ),
        ),
    ),
    BugClass(
        id="evidence.bound_read_as_measured_value",
        invariant=(
            "An observation that only bounds a fact never gates as the fact. "
            "The largest power of two dividing a symbol's address bounds its "
            "declared alignment from above, and a binary that no longer calls "
            "__stack_chk_fail shows no canary was emitted, not that the "
            "protector flag was weakened. A finding drawn from such a bound "
            "keeps its RISK only where a corroborating fact establishes it "
            "(an old declared alignment the new placement fails; a recorded "
            "per-unit protector setting that weakened). Otherwise it is kept "
            "and demoted with its rule, or, when the corroborating fact was "
            "not collected, kept and marked as resting on weaker evidence."
        ),
        # Found by the config-matrix edit corpus (#1958) on an -O0 -> -O2
        # rebuild with no source change; recorded as residues by #1960, which
        # tried a section sh_addralign cap and reverted it (a stripped image
        # must dump the same facts).
        fixed_by=(1958, 1960),
        seed_tests=(
            "tests/test_stack_protector_census.py",
            "tests/test_address_alignment_bound.py",
            "tests/unit/storage/test_cu_stack_protector_fact.py",
            "tests/test_rebuild_toolchain_drift_integration.py",
        ),
        public_surfaces=("cli",),
        axes={
            "compiler": ("gcc", "clang", "clang -grecord-command-line"),
            "word_size": ("64", "32"),
            "evidence": ("binary", "dwarf", "headers"),
            "frontend": ("castxml", "clang"),
            "census_state": ("unchanged", "weakened", "partial", "unknown"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "castxml 0.7 emits no align attribute on a Variable, so "
                    "under castxml headers a dropped _Alignas is reported but "
                    "demoted: the old declared requirement is unknown "
                    "(extraction.variable_alignment_misread_as_declared)."
                ),
                reference="docs/contribute/known-gaps.md",
            ),
            KnownGap(
                description=(
                    "Without DWARF (or with clang's default producer string) "
                    "no unit records the protector, so a canary no frame "
                    "needs keeps its RISK, marked as weaker evidence."
                ),
                reference="docs/contribute/known-gaps.md",
            ),
        ),
    ),
    BugClass(
        id="classification.name_shape_as_contract_membership",
        invariant=(
            "A symbol's spelling answers how it is *represented* and what "
            "convention it follows -- never whether it is in the "
            "compatibility contract. Two corollaries the report layer must "
            "honour: (a) a name-derived bucket (RTTI/vtable, "
            "internal-namespace-by-convention, version segment) may be "
            "counted and described, but never presented as evidence that a "
            "finding is not a public break -- a vtable change on a public, "
            "user-derivable class is one, and a `vN` segment states an API "
            "version, not a stability promise; (b) when a name *is* parsed "
            "for a scope-convention answer, only the scope that OWNS the "
            "entity counts. A mangled name embeds its parameter types, so a "
            "whole-string scan attributes a parameter's namespace to the "
            "function, and an entity merely named like a convention "
            "namespace is not in one."
        ),
        fixed_by=(1231,),
        seed_tests=(
            "tests/test_symbol_origin_ownership_properties.py",
            "tests/test_surface_breakdown.py",
            "tests/test_policy_experimental_namespaces.py",
            "tests/test_diff_namespaces.py",
            "tests/test_cxx_artifact_symbol_kind.py",
            "tests/test_visibility_leak_owned_name.py",
        ),
        known_gaps=(
            KnownGap(
                description=(
                    "Corollary (b) is now structural (the real Itanium "
                    "nested-name parser resolves the owner) and generated "
                    "against an independent oracle -- the seed test builds "
                    "each mangled name from known components with its own "
                    "encoder rather than re-deriving the answer through the "
                    "parser under test. Two residual gaps. First, the "
                    "fallback for shapes that parser does not model "
                    "(constructors, destructors, operators) is still a "
                    "textual scan of the region before the first `E`; it errs "
                    "safe (a template argument's own `E` truncates it early, "
                    "under-detecting rather than over-detecting) and is "
                    "covered only by enumerated sibling cases -- teaching the "
                    "structural parser those productions is the real fix. "
                    "Second, and larger: corollary (a) is enforced only by "
                    "making the report stop *claiming* membership it cannot "
                    "establish. The positive half -- classifying these "
                    "findings against a resolved contract -- is ADR-049's "
                    "`--contract` machinery, which the surface breakdown does "
                    "not consult at all; the JSON `abi_surface_breakdown` "
                    "block still uses the `rtti_churn`/`internal_churn` key "
                    "names, kept for report-schema stability and now "
                    "contradicted by the prose beside them. A third, adjacent "
                    "defect from the same report is tracked separately in "
                    "docs/contribute/known-gaps.md: `Visibility.PUBLIC` used "
                    "as a proxy for declaration presence, which is an "
                    "evidence-selection problem rather than a naming one."
                ),
                reference="docs/contribute/known-gaps.md",
            ),
        ),
    ),
    BugClass(
        id="classification.default_branch_asserts_more_than_inputs",
        invariant=(
            "A classifier's final, unguarded `return` may not be the "
            "strongest claim in its vocabulary. Every outcome must be an "
            "affirmative classification whose claim is entailed by the "
            "inputs; a pair that cannot be placed gets its own explicit "
            '"cannot place" outcome, never the label with the most '
            "specific prose. The guard is a property over generated "
            "input pairs asserting entailment (an outcome claiming a "
            "name or location change may only be returned where the "
            "names or locations actually differ), not a fixed example "
            "per branch \u2014 and it must hold for the *catalog* text and "
            "verdict tier of the kind emitted, not only for the rendered "
            "sentence, since a render-time rewrite leaves the claim "
            "standing everywhere else."
        ),
        # v19 oneAPI scan: `graph_reconcile_outcome.classify` fell through
        # to OUTCOME_RECONCILED ("both the qualified name and the
        # declaring-file evidence changed together", severity risk) for
        # every pair that was neither renamed, moved, nor coordinate-only.
        # All 234 of a oneTBB header graph's reconciled calls were
        # `source_decl` pairs whose qualified name, source_relative and
        # two-sided declaring file were byte-identical; 13 findings had
        # `old_value == new_value`. PR #1232 corrected the rendered prose
        # for that population and the claim survived in the ChangeKind's
        # own `impact` text and RISK verdict, which is why prose was not
        # the fix.
        fixed_by=(1232, 1321),
        seed_tests=(
            "tests/test_graph_reconcile_outcome_properties.py",
            "tests/test_graph_reconcile_coordinate_outcome.py",
            # Same shape in provenance: an include root the run cannot
            # place as public fell through to PRIVATE_HEADER -- the label
            # that licenses dropping a finding -- rather than to UNKNOWN,
            # the vocabulary's own "cannot place" outcome. Fixed once in
            # `provenance`, then a second time in `buildsource.header_graph`,
            # which called the shared fold and discarded the half carrying
            # the answer.
            "tests/test_dependency_include_root_ownership.py",
            # Third instance, one layer up (ADR-078): `classify_effective_
            # change`'s final `return QUALITY_ISSUES` -- the residue of
            # COMPATIBLE minus additions -- claimed "a quality problem" for
            # findings proving nothing changed, and strict gated on it.
            # Informational outcomes now get their own category.
            "tests/test_informational_never_gates.py",
        ),
        public_surfaces=("cli",),
        axes={
            "name_evidence": ("identical", "coordinates_only", "renamed"),
            "location_evidence": (
                "identical",
                "differing",
                "absent_both",
                "absent_one",
            ),
            "kind": ("type", "source_decl"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "The entailment property is stated for this one "
                    "classifier. No mechanical sweep finds other "
                    "classifiers whose final branch returns the "
                    "strongest label in their vocabulary; a second "
                    "instance elsewhere would still be found by hand."
                ),
                reference="docs/contribute/plans/bug-class-regression-testing.md",
            ),
        ),
    ),
    BugClass(
        id="release.cartesian_product_contract",
        invariant=(
            "A comparison whose candidate is a *set* of artifacts sharing one "
            "declared contract judges the contract against the set, not "
            "against each member independently. Concretely, for N members "
            "sharing one public header surface: an obligation the set "
            "satisfies is satisfied for every member (no member is short of "
            "a sibling's declaration), a fact several members observe "
            "identically is reported once with every member attributed, and "
            "the reported finding count therefore does not grow with the "
            "number of members that merely share the surface. The failure "
            "this closes is a cardinality law, not a bad finding: N members "
            "x |surface| manufactured findings, none of them a real "
            "compatibility signal. Its honesty half: when a member's "
            "evidence was never read, an obligation nothing else satisfies "
            "is recorded as unresolved with the coverage gap named -- never "
            "concluded as missing from the set, which would rest a "
            "high-confidence conclusion on unread evidence."
        ),
        fixed_by=(1328,),
        seed_tests=(
            "tests/test_release_public_surface.py",
            "tests/test_release_public_surface_drivers.py",
            "tests/test_release_surface_acquisition_context.py",
            "tests/test_release_public_surface_integration.py",
        ),
        public_surfaces=("cli",),
        axes={
            "members": ("2", "3", "8", "28"),
            "coverage": ("complete", "failed_member", "no_export_table"),
            "evolution": ("introduced", "resolved", "persistent", "not_evaluated"),
            "export_binding": ("default", "non_default_version_alias"),
            # The set-level acquisition must parse under the configuration
            # the per-member pass honors, not only key on it.
            "acquisition_context": ("absent", "resolved_compile_context"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "The invariant is stated for every set-shaped "
                    "comparison this build has: the directory/package "
                    "release fan-out, a stored BundleFacts baseline against "
                    "a live release, two stored documents, and a "
                    "multi-library ABICC descriptor "
                    "(tests/test_release_public_surface_drivers.py). The "
                    "driver inventory itself is not mechanically enforced -- "
                    "no gate fails when a fifth multi-member driver is "
                    "added, so a new one would still be found by hand."
                ),
                reference="docs/learn/products-not-libraries.md",
            ),
            KnownGap(
                description=(
                    "Moving a check to the set level moves what its answer "
                    "depends on: the set-level acquisition must honor every "
                    "AST-affecting input the per-member pass honors, or the "
                    "move turns a reported finding into a silently lost one. "
                    "Covered for `CompileContext` by an exhaustive field "
                    "sweep; an AST-affecting input that is *not* a field of "
                    "that object (a future config key read elsewhere) would "
                    "still be found by hand."
                ),
                reference="tests/test_release_public_surface.py",
            ),
            KnownGap(
                description=(
                    "Output cardinality is closed; storage cardinality is "
                    "not. Each member snapshot still persists its own copy "
                    "of the shared header evidence, so a stored product "
                    "baseline remains O(surface x members) on disk even "
                    "though the report and the reconciliation are not."
                ),
                reference="docs/learn/products-not-libraries.md",
            ),
        ),
    ),
    BugClass(
        id="classification.one_spelling_of_a_path_treated_as_its_identity",
        invariant=(
            "A filesystem path is a *spelling*, not an identity. Two "
            "spellings of one local tree -- a symlink and its real path -- "
            "must reach the same ownership answer whichever side names "
            "which, so a declared root and a parser-reported source "
            "location are matched over the set of spellings each may "
            "legitimately carry, in both directions. The safety half is "
            "equally an invariant and is what rules out the obvious fix of "
            "resolving everything: the lexical spelling is persistent "
            "evidence (it is what a stored snapshot carries and what a "
            "configuration digest is computed over) and is never replaced, "
            "a canonical spelling is an optional local matching alias and "
            "is taken only when the path is rooted in the *running* "
            "platform's own syntax and resolves without error -- so a "
            "POSIX-rooted string on Windows is never drive-anchored, a "
            "drive/UNC spelling on POSIX is never reinterpreted, a "
            "cross-machine stored path is never required to exist, and a "
            "resolution failure degrades to lexical matching rather than "
            "failing extraction. Aliasing only ever *adds* spellings, "
            "which bounds it in both directions: no input that matched "
            "before an alias existed stops matching, and no path outside "
            "the tree actually declared starts matching -- recognizing a "
            "second spelling of the declared tree is the fix, widening "
            "the tree is not."
        ),
        fixed_by=(1330,),
        seed_tests=(
            "tests/test_provenance_path_aliases.py",
            "tests/test_provenance_symlink_fixture.py",
        ),
        axes={
            "root_shape": ("file", "directory", "relative", "absolute"),
            "path_syntax": ("posix", "windows-drive", "unc"),
            "locality": ("local-resolvable", "missing", "cross-machine"),
            "direction": ("symlinked-root", "symlinked-declaration"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "The real-symlink filesystem cases skip on Windows, "
                    "where creating a symlink needs a privilege CI may not "
                    "hold; only the pure path-alias rules (including both "
                    "platforms' syntax rules, via a mocked `os.name`) run "
                    "there."
                ),
                reference="tests/test_provenance_path_aliases.py",
            ),
            KnownGap(
                description=(
                    "Alias equivalence is established for local trees "
                    "reachable through a symlink. Two spellings that are "
                    "the same tree only via a bind mount, a hardlinked "
                    "directory tree, or a case-insensitive filesystem are "
                    "not recognized -- `realpath` does not relate them "
                    "either, so they still require the declared and "
                    "reported spellings to agree lexically."
                ),
                reference="abicheck/extract/declaration_provenance.py",
            ),
        ),
    ),
    BugClass(
        id="classification.source_only_change_scored_as_binary_break",
        invariant=(
            "A change's verdict follows what it does to already-built "
            "consumers, not the strongest kind any producer emitted for it. "
            "A change that only narrows what source may do (a removed "
            "typedef or type, a by-value field gaining const, a pointee "
            "qualifier lost) is an API break, not a binary one; a change "
            "that keeps every call compiling but alters the caller contract "
            "(restrict added, a single pointee gaining const, DEFAULT -> "
            "PROTECTED visibility) is a risk, not compatible; and a "
            "spelling-only difference the binary vouches for (a typedef "
            "respelled under an unchanged Itanium name) is no change -- "
            "while a real pointer-level change under the same stale name "
            "is still reported."
        ),
        fixed_by=(1519,),
        seed_tests=(
            "tests/test_deleted_function_bodies.py",
            "tests/test_source_contract_direction.py",
            "tests/test_family_f4_heuristics.py",
        ),
        public_surfaces=("compare",),
        axes={
            "direction": ("added", "removed", "deeper level"),
            "indirection": ("by value", "pointer", "reference", "multi-level"),
            "producer": ("castxml", "clang", "dwarf-only"),
            "mangling": ("itanium", "extern C"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "A pointee qualifier on a function's return type, and a "
                    "behavioral regression behind an unchanged declaration "
                    "(catalog case208), are not classified by direction."
                ),
                reference="docs/contribute/known-gaps.md",
            ),
        ),
    ),
    BugClass(
        id="detector.selector_axis_unstamped",
        invariant=(
            "A detector supplies the evidence its policy selectors need. "
            "An aggregate reports weak binding only when every removed member "
            "is WEAK and reports None if any binding is unknown. Base kinds "
            "in `change_kind:` or `overrides:` match their `*_elf_only` variant "
            "regardless of whether headers are supplied. The symbol-free "
            "`public_surface_shrank` roll-up is disposed of exactly when every "
            "covered removal is. For target-qualified device-source labels, "
            "suppression and reclassification also match the declaration name. "
            "Acknowledgment retains the target-qualified finding identity."
        ),
        fixed_by=(1630,),
        seed_tests=(
            "tests/test_template_finding_binding.py",
            "tests/test_export_loss_binding_unit.py",
            "tests/test_family_f1_evidence_ablation.py",
            "tests/test_suppression_elf_only_variant.py",
            "tests/test_suppression_elf_only_variant_e2e.py",
            "tests/test_override_elf_only_variant.py",
            "tests/test_surface_rollup_disposition.py",
            "tests/test_surface_rollup_disposition_e2e.py",
            "tests/test_sycl_source_replay.py",
        ),
        public_surfaces=("reclassify", "json_report"),
        axes={"evidence": ("header", "elf")},
    ),
    BugClass(
        id="detector.undeclared_export_shrink_silent",
        invariant=(
            "In header mode with no declared contract, every default-"
            "visibility export the old library carried and the new one lost "
            "is reported as a removal finding, whether or not a public header "
            "declares it, at any shrink size, for C and C++-mangled names, "
            "functions and data, versioned or not; the run is BREAKING "
            "(ADR-063 2026-10-01 amendment, catalog case182). An unchanged "
            "export set and the loss of hidden-visibility symbols that were "
            "never exported produce no removal."
        ),
        fixed_by=(1308,),
        seed_tests=(
            "tests/test_undeclared_export_shrink.py",
            "tests/test_undeclared_export_shrink_integration.py",
            "tests/test_abi_surface_direction.py",
            # F1 harness: header-declaration ablation cell
            "tests/test_family_f1_evidence_ablation.py",
        ),
        public_surfaces=("cli", "json_report"),
        axes={
            "evidence": ("header", "elf"),
            "language": ("c", "c++"),
            "symbol": ("function", "variable"),
            "versioning": ("unversioned", "version script"),
            "header_coverage": ("none declared", "some declared"),
            "frontend": ("castxml",),
        },
    ),
    BugClass(
        id="detector.removal_from_header_enumeration",
        invariant=(
            "An entity castxml records only while the header instantiates it "
            "(a function-template instance, a class-template specialization "
            "and its implicit members, inline methods and static data "
            "members) is not removed when the new header merely stops "
            "instantiating it while the pattern it was instantiated from (the "
            "primary template, or a partial specialization) is still declared. "
            "Its outcome follows the new export table: still exported -> no "
            "finding; export lost and old exported -> "
            "func_visibility_changed/var_visibility_changed (BREAKING); old "
            "not exported -> no finding. The origin is proven by castxml's "
            "declaring line or by the clang AST's structure (a macro-produced "
            "class-head included), and a producer that contradicts the other "
            "voids it. A deleted explicit or partial specialization, a removed "
            "template, a non-template entity, and an old record whose "
            "instantiation origin was not proven keep their removal kinds."
        ),
        fixed_by=(1661,),
        seed_tests=(
            "tests/test_template_export_loss_declaration_presence.py",
            "tests/test_class_template_specialization_origin_integration.py",
            "tests/test_class_template_origin_unit.py",
            "tests/test_template_export_loss_declaration_presence_unit.py",
            "tests/test_class_template_specialization_absence_unit.py",
            # F1 harness: inventories RecordType.specialization_declared_fact
            "tests/test_family_f1_evidence_ablation.py",
        ),
        public_surfaces=("cli",),
        axes={
            "entity": (
                "free function template",
                "member function template",
                "class-template method",
                "class-template static data member",
                "implicit special member",
                "specialization record",
            ),
            "header": (
                "still instantiates",
                "stops instantiating",
                "extern template",
                "explicit specialization removed",
                "template removed",
                "macro-produced class-head",
                "partial specialization kept",
                "partial specialization deleted or replaced",
                "explicit specialization on the primary's line",
            ),
            "export": ("to_local", "to_absent", "to_hidden"),
            "frontend": ("castxml", "castxml + clang header graph"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "An old snapshot with neither origin record, a dump made "
                    "without clang (macro-produced class-head, partial "
                    "specialization), or an explicit instantiation the new "
                    "header drops keeps type_removed."
                ),
                reference=(
                    "docs/contribute/known-gaps/"
                    "class-template-specialization-members-a-new-header-stops-enumerating.md"
                ),
            ),
        ),
    ),
    BugClass(
        id="classification.non_entity_finding_feeds_contract_coverage",
        invariant=(
            "A finding whose subject is not a declaration of the library "
            "under test -- an import/dependency edge, a binary-wide, build "
            "or toolchain fact, a statement about the analysis (each "
            "declared by the kind's mandatory catalog contract_subject), or "
            "a symbol the C++ runtime or toolchain owns -- is never left "
            "UNKNOWN_UNRESOLVED by contract evaluation, so it never reaches "
            "contract_coverage_failures and never raises exit 1, whatever "
            "the contract mode, the header evidence, or whether either "
            "snapshot's ELF table lists the symbol. Policy keeps scoring "
            "it (a strict preset still gates an import), and any report "
            "count of gating findings sums only evaluated findings."
        ),
        # SVS PR 387 field scan: libsvs_c_api v0.5.0 -> rebuild exited 1 on
        # 22 unsuppressible finding_unresolved records (10 imported_symbol_
        # added, 8 leaked-dependency, 2 std:: binding, 2 imports removed);
        # the Markdown named six out-of-contract statics as the gate cause.
        fixed_by=(1751, 1770),
        seed_tests=(
            "tests/test_contract_toolchain_runtime_origin.py",
            "tests/test_family_f1_evidence_ablation.py",
            "tests/unit/report/test_review_groups.py",
            "tests/test_informational_never_gates.py",
            "tests/test_toolchain_drift_stated_contract.py",
            "tests/test_toolchain_drift_stated_contract_integration.py",
            "tests/test_contract_mode_differential_corpus.py",
            "tests/test_contract_subject_totality.py",
        ),
        public_surfaces=("cli",),
        axes={
            # The whole ChangeKind catalog, by its declared contract subject
            # (the 2026-10 ADR-049 amendment; a probe found 59 binary/build
            # kinds still unresolved after #1751).
            "kind": (
                "declaration",
                "dependency_edge",
                "binary_wide",
                "build_fact",
                "analysis",
                "leaked_dependency",
            ),
            "mode": ("adaptive", "public", "exports", "all"),
            "subject": (
                "declared_public",
                "undeclared_own_export",
                "runtime_std_name",
                "import",
                "sentinel",
            ),
            "header_evidence": ("resolvable", "unresolvable"),
            "elf_table": ("lists_symbol", "omits_symbol"),
            "toolchain_drift": (
                "none",
                "opt_level",
                "inline_imports",
                "static_runtime",
            ),
        },
    ),
    BugClass(
        id="identity.type_index_bare_name_collision",
        invariant=(
            "AbiSnapshot's type index keys a record on its qualified identity "
            "(qualified_name or name, the key old/new type matching uses): "
            "records sharing a bare name in distinct scopes never collide, never "
            "log a first-wins duplicate, and a lookup resolves the declared "
            "record; a bare spelling shared by several scopes resolves to "
            "nothing rather than the first one indexed. Only a duplicate "
            "qualified identity is a first-wins drop."
        ),
        fixed_by=(1316, 1621),
        seed_tests=(
            "tests/test_type_index_qualified_identity.py",
            "tests/test_type_index_backend_shapes.py",
            "tests/test_model_warning_hygiene.py",
            "tests/test_field_shapes.py",
            "tests/test_family_f3_identity.py",
            "tests/test_bare_key_identity_collision.py",
        ),
        axes={
            "scope": (
                "sibling namespaces",
                "nested namespace",
                "class-scoped nested type",
                "global next to namespaced twin",
                "DWARF-style qualified name",
            ),
            "lookup": ("qualified", "unambiguous bare", "ambiguous bare"),
        },
    ),
    BugClass(
        id="identity.benign_duplicate_declaration_key",
        invariant=(
            "A function key declared more than once only in system "
            "(dependency) headers outside the public set, with signatures "
            "equal modulo cv-qualification, is one entity: the dump keeps "
            "exactly its first declaration whatever the order, and indexing "
            "logs no first-wins duplicate; a same-key group with a member in "
            "the library's own headers (public, private, or with no public "
            "set given), or with conflicting signatures or exception "
            "specifications, is kept and still warns."
        ),
        fixed_by=(1797,),
        seed_tests=(
            "tests/test_castxml_duplicate_declarations.py",
            "tests/test_model_warning_hygiene.py",
            "tests/test_family_f3_identity.py",
        ),
        public_surfaces=(),
        axes={
            "shape": (
                "glibc cv overload",
                "std ctor placeholder",
                "mingw va_list spelling",
                "conflicting",
            ),
            "provenance": (
                "system",
                "mingw-w64 sysroot",
                "public",
                "private",
                "installed library private header",
                "no public set",
            ),
            "frontend": ("castxml",),
        },
    ),
    BugClass(
        id="identity.surface_metric_counts_redeclarations",
        invariant=(
            "Public symbol counts and export counts count a symbol once. "
            "Keeping a module interface declaration and defining the same "
            "symbol in its private fragment does not change surface size. "
            "Distinct mangled overloads continue to count separately."
        ),
        fixed_by=(2211,),
        seed_tests=(
            "tests/test_family_f3_identity.py",
            "tests/test_private_module_fragment.py",
            "tests/test_surface_graph.py",
        ),
        axes={
            "declarations": (
                "one definition",
                "declaration and definition",
                "overloads",
            )
        },
    ),
    BugClass(
        id="evidence.detector_answer_depends_on_frontend_spelling",
        invariant=(
            "The same declarations spelled by either header frontend -- castxml's "
            "bare leaf with recorded slot identities, clang's scope-relative "
            "spelling, or the fully qualified form hand-built fixtures use -- "
            "produce the same kept and demoted ChangeKinds and the same verdict. "
            "A detector resolves a type spelling to the record it names (C++ "
            "name lookup from the writing scope, template arguments included), "
            "never by matching the spelling; a bare type-change symbol is read "
            "through its one qualified record. Detector unit fixtures run in "
            "every frontend spelling, pinned to real dumps."
        ),
        fixed_by=(1918,),
        seed_tests=(
            "tests/test_detector_frontend_spelling.py",
            "tests/test_detector_oracle.py",
            "tests/test_frontend_spelling_integration.py",
            "tests/test_clang_record_layout_dump.py",
            "tests/test_family_f8_target_parity.py",
        ),
        public_surfaces=("cli",),
        axes={
            "frontend": ("castxml", "clang"),
            "leak_path": (
                "inheritance",
                "virtual_base",
                "by_value_field",
                "alias_template_field",
                "signature",
                "template_argument",
                "nested_template_instance",
                "pointer_only",
            ),
            "same_leaf": ("public_holder", "internal_holder"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "castxml records no identity for a base, so a bare base "
                    "leaf shared by two records that C++ lookup from the "
                    "derived scope does not reach stays unresolved."
                ),
                reference="docs/contribute/known-gaps.md",
            ),
        ),
    ),
    BugClass(
        id="evidence.spelling_used_as_a_semantic_model",
        invariant=(
            "A property of a declaration that the ABI encodes -- linkage, "
            "template-ness, mangling shape -- is read from the encoding, "
            "not from how a display name happens to be spelled. A backend "
            "may report a bare display name for an entity whose mangling "
            "says otherwise, so any check keyed on the spelling silently "
            "misses exactly the population it was written to cover: "
            "`is_specified` spelled bare, mangled "
            "`_Z12is_specifiedI12OptionalBoolEbT_`, acquired an "
            "unconditional dynamic-export obligation although a consumer "
            "taking its address links and runs with no library at all. "
            "Where the encoding cannot answer (a non-Itanium spelling, an "
            "unmodelled production), the fallback's answer is 'unknown', "
            "never a confident negative. The same holds for *which* record "
            "a type slot names: `api()` spelled `Cache *` with "
            "`ns1::Cache` and `ns2::Cache` both declared is answered by the "
            "header backend's type graph (schema v54 slot identities), not "
            "by the bare spelling; a slot with no captured identity leaves "
            "the contract decision unresolved rather than confirming either "
            "same-leaf record."
        ),
        fixed_by=(1308,),
        seed_tests=(
            "tests/test_export_reconciliation_and_obligations.py",
            "tests/test_contract_type_identities.py",
            "tests/test_clang_type_evidence.py",
            "tests/test_contract_type_identities_integration.py",
            # Schema v69: a type slot's ABI fact, not its spelling, decides an
            # ABI-identical retype (`long` against `long long`). The lane tests
            # run the real castxml and clang backends through the CLI.
            "tests/test_abi_equivalent_retype.py",
            "tests/test_abi_retype_lanes.py",
            "tests/test_restrict_lanes.py",
            "tests/test_callable_aliases.py",
        ),
        axes={"frontend": ("castxml", "clang")},
        known_gaps=(
            KnownGap(
                description=(
                    "The clang JSON header backend records no slot "
                    "identities -- its `qualType` carries no declaration "
                    "reference -- so under `--ast-frontend clang` (and for "
                    "DWARF or pre-v54 snapshots) a same-leaf record's break "
                    "stays UNKNOWN_UNRESOLVED and only raises the coverage "
                    "floor."
                ),
                reference="docs/contribute/known-gaps.md",
            ),
            KnownGap(
                description=(
                    "Covers the export-obligation call sites (function and "
                    "variable) only. Other checks in this repository still "
                    "read display spellings for semantic questions -- "
                    "`_looks_templated` survives as the documented "
                    "fallback, and the MSVC path has no structural parser "
                    "at all, so for a PE/COFF mangling the spelling "
                    "heuristic remains the whole answer rather than a "
                    "fallback."
                ),
                reference="docs/contribute/known-gaps.md",
            ),
        ),
    ),
    BugClass(
        id="compare.glibcxx_dual_abi_flip_below_churn_threshold",
        invariant=(
            "A libstdc++ dual-ABI flip (_GLIBCXX_USE_CXX11_ABI 0 <-> 1) is "
            "reported for every number of re-mangled exports, not only when "
            "at least five removed and five added symbols churn: each export "
            "whose demangled identity agrees once the dual-ABI spellings are "
            "removed, and whose cxx11 tag differs, is one flipped function; a "
            "library with no std::string reports no flip, in either direction."
        ),
        fixed_by=(2111,),
        seed_tests=(
            "tests/test_glibcxx_dual_abi_pairing.py",
            "tests/test_family_f3_identity.py",
        ),
        axes={
            "count": ("1", "2", "8"),
            "direction": ("0to1", "1to0"),
            "lane": ("binary-only",),
        },
    ),
    BugClass(
        id="comparability.runtime_abi_selector_refused_instead_of_reported",
        invariant=(
            "A rebuild under the other libstdc++ dual ABI "
            "(_GLIBCXX_USE_CXX11_ABI) is compared, not refused, on every "
            "evidence lane: header parses that differ only in that selector "
            "pass the comparability gate, and when the public surface uses "
            "a type the selection changes (std::string family, std::list, by "
            "signature, variable or record) the pair reports "
            "glibcxx_dual_abi_changed and exits 4, in both directions; a "
            "same-selection rebuild reports neither the kind nor a drift "
            "record, and any other differing macro or profile field still "
            "refuses."
        ),
        fixed_by=(1978,),
        seed_tests=(
            "tests/test_glibcxx_dual_abi_integration.py",
            "tests/unit/compare/test_glibcxx_dual_abi_detector.py",
        ),
        public_surfaces=("cli",),
        axes={
            "lane": ("headers", "binary+dwarf"),
            "direction": ("1to0", "0to1"),
            "surface": ("std_string_param", "std_list_param", "embedding_record"),
            "selection_evidence": (
                "header_macro_ops",
                "re_mangled_exports",
                "debug_info_type_names",
            ),
            "control": ("same_default", "same_abi0", "headers", "binary_only"),
        },
    ),
    BugClass(
        id="classification.unresolvable_symbol_version_scored_as_risk",
        invariant=(
            "A symbol-version transition is a binary break exactly when a "
            "(symbol, version) reference an old consumer recorded no longer "
            "resolves in the new library -- the dynamic loader's binding rule, "
            "independent of whether the change looks intentional. Moving a "
            "symbol's default version while keeping the old one as an alias "
            "is compatible; moving it without keeping the old one is breaking, "
            "even when the old node still exists for other symbols."
        ),
        # Found by the generated edit corpus (#1958).
        fixed_by=(1958, 1977),
        seed_tests=("tests/test_symbol_version_binding.py",),
        axes={
            "old version": ("LIBX_1.0", "LIBX_2.0"),
            "new versions": ("one node", "both nodes"),
            "new default": ("same as old", "other node"),
            "evidence": ("synthetic ElfMetadata", "gcc-built .so + loader run"),
        },
    ),
    BugClass(
        id="classification.demangled_signature_used_as_entity_name",
        invariant=(
            "A check that groups functions by name (an overload set, the "
            "instantiations of one template) keys on the entity's name: the "
            "scope, the leaf and nothing else. The demangled form of a real "
            "Itanium symbol is a signature -- it carries the parameter list, "
            "and for a function template the return type -- so keying on it "
            "puts every overload and every instantiation in a group of its "
            "own, and the check never fires on a header snapshot (whose "
            "functions carry real manglings) although it passes on fixtures "
            "with invented ones."
        ),
        # Found by the generated edit corpus (overload_rerouted,
        # explicit_instantiation_dropped).
        fixed_by=(2027,),
        seed_tests=("tests/test_template_stem_real_mangling.py",),
        axes={
            "parameter type": (
                "int",
                "long",
                "double",
                "float",
                "char",
                "unsigned int",
            ),
            "set size": ("one", "two", "three"),
            "shape": ("free-function overload", "function-template instantiation"),
            "change": ("swap", "pure addition", "pure removal", "drop one", "drop all"),
        },
    ),
    BugClass(
        id="classification.member_pointer_base_layout_impact_identity",
        invariant=(
            "Use compiler-resolved member-pointer owners for base layout attribution. "
            "A same-named record in another scope and a pointer to the base "
            "are distinct from the affected derived record."
        ),
        fixed_by=(2255,),
        seed_tests=("tests/test_member_pointer_base_adjustment.py",),
        public_surfaces=("cli",),
        axes={
            "base layout": ("identity", "both reorder directions"),
            "declarator": ("using", "typedef", "direct", "pointer", "lref", "rref"),
            "owner": ("derived", "base", "same leaf in another namespace"),
            "frontend": ("clang", "castxml"),
            "operand": ("live", "saved"),
        },
    ),
    BugClass(
        id="classification.method_qualifier_replacement_identity",
        invariant=(
            "A qualifier finding across different symbols requires one removed "
            "and one added member with the same scoped name and explicit "
            "parameter list. Unrelated owners and ambiguous overload groups "
            "retain their independent symbol findings."
        ),
        fixed_by=(2255,),
        seed_tests=("tests/test_pack_index_method_replacements.py",),
        public_surfaces=("cli",),
        axes={
            "owner": ("same", "different", "ambiguous overload group"),
            "edit": ("return", "qualifiers", "both", "equivalent index spelling"),
            "frontend": ("clang", "castxml"),
            "operand": ("live", "saved"),
        },
    ),
    BugClass(
        id="classification.one_sibling_of_a_change_kind_family_read",
        invariant=(
            "A detector that reacts to a kind of change (a field removed, a "
            "field added) reacts to every ChangeKind the catalog uses for it, "
            "not to the one sibling its author had in mind: a field addition "
            "is `type_field_added`, `type_field_added_compatible` or "
            "`union_field_added`, whichever the layout diff chose."
        ),
        # Found by the generated edit corpus
        # (pimpl_member_renamed_under_inline_accessor).
        fixed_by=(2027,),
        seed_tests=("tests/test_inline_body_rename_field_kinds.py",),
        axes={
            "removal kind": ("type", "struct", "union"),
            "addition kind": ("type", "type compatible", "union"),
            "record": ("internal", "public"),
        },
    ),
    BugClass(
        id="observability.declared_value_misses_observed_emission",
        invariant=(
            "If the compare path emits kind K for a run with evidence "
            "configuration C on platform P, then K's observable_at for P's "
            "condition observes C. Emission proves observability, so a "
            "declared value that does not cover an observed emission is "
            "wrong, whichever way it errs: an ELF condition on a kind the "
            "Mach-O and PE runs emit, or a {B,D}/{B,H} requirement on a kind a "
            "binary-only run emits through the ordinary diff. The oracle is "
            "the emission itself, never the declaration table."
        ),
        fixed_by=(2072,),
        seed_tests=(
            "tests/test_observable_at_matches_emission.py",
            # The ELF visibility input: a localized header-declared function is
            # emitted at binary depth, so FUNC_VISIBILITY_CHANGED is observable at {B} on ELF.
            "tests/test_abi_edit_corpus_matrix.py",
        ),
        public_surfaces=("abicheck.checker.compare",),
        axes={
            "platform": ("elf", "pe", "macho"),
            "evidence": ("export-table-only {B}", "header-backed {B,H}"),
        },
    ),
    BugClass(
        id="classification.lane_missing_a_fact_another_lane_carries",
        invariant=(
            "A detector whose fact one evidence lane encodes reads it there: a "
            "mangled name's parameter types (SYCL_OVERLOAD_SET_REMOVED at {B}), "
            "a system typedef or class call trait a public declaration reaches "
            "(TIME64_ABI_CHANGED, VALUE_ABI_TRAIT_CHANGED on the GCC header "
            "backend as on CastXML), and a threshold sums every finding shape "
            "it counts (versioned-scheme pairs and renames)."
        ),
        # Found by the nightly edit corpus (2026-12-14).
        fixed_by=(),
        seed_tests=(
            "tests/test_sycl_overload_mangled_evidence.py",
            "tests/test_gcc_projection_spelled_facts.py",
            "tests/test_versioned_symbol_scheme.py",
        ),
        axes={
            "lane": ("binary", "dwarf", "gcc headers"),
            "fact": ("mangled params", "system typedef", "call trait", "rename count"),
        },
    ),
)
