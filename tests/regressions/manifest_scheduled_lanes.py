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
"""Bug classes the scheduled lanes (edit corpus, real libraries, catalog) found."""

from __future__ import annotations

from .bug_class_schema import BugClass

__all__ = ["SCHEDULED_LANE_BUG_CLASSES"]


SCHEDULED_LANE_BUG_CLASSES: tuple[BugClass, ...] = (
    BugClass(
        id="compare.declaration_order_read_as_vtable_order",
        invariant=(
            "A class's vtable changed only when a slot did. Virtuals listed in "
            "source order are compared by the slot the debug info states, and an "
            "override of a primary base's virtual takes that base's slot whatever "
            "namespace the base is in and wherever the class declares it. The "
            "defect shape: declaring an implicit destructor moved it to the front "
            "of the list, and a base joined by leaf name was not recognised."
        ),
        fixed_by=(2424,),
        seed_tests=("tests/test_vtable_inherited_destructor_slot.py",),
        public_surfaces=("cli",),
        axes={
            "compiler": ("g++", "clang++"),
            "base": ("direct", "through a middle class", "after a plain base"),
            "slot": ("recorded", "inherited destructor", "introduced destructor"),
        },
    ),
    BugClass(
        id="policy.build_option_scored_over_the_result_it_controls",
        invariant=(
            "An option that only decides what a binary contains is not a risk of "
            "its own once both binaries were read for it: the result is compared "
            "directly, and the option's finding stays recorded with the rule that "
            "lowered it. With either result unread, partial, or of an unknown "
            "target, the option keeps its verdict."
        ),
        fixed_by=(2424,),
        seed_tests=("tests/test_export_policy_evidence.py",),
        public_surfaces=("cli",),
        axes={
            "export table": ("read", "partly read", "unread"),
            "target": ("known", "unknown"),
        },
    ),
    BugClass(
        id="tests.gate_rescores_a_finding_from_its_kind",
        invariant=(
            "A gate over reports counts a finding as the report scored it. One "
            "that a named policy rule lowered is not a break, one lowered "
            "without a rule still is, and both stay in the counts the baseline "
            "watches."
        ),
        fixed_by=(2424,),
        seed_tests=("tests/test_real_library_corpus_matrix.py",),
        axes={
            "decision": ("compatible", "risk", "api_break", "breaking", "absent"),
            "rule": ("named", "absent"),
        },
    ),
    BugClass(
        id="abiforge.verdict_vocabulary_lags_the_product",
        invariant=(
            "The independent verifier ranks every verdict a report can state, in "
            "the product's order. A verdict added to the product and missing "
            "there raised ValueError and stopped the whole campaign."
        ),
        fixed_by=(2424,),
        seed_tests=("tests/test_abiforge_claim_verifier.py",),
    ),
    BugClass(
        id="extraction.portable_fact_read_on_one_architecture",
        invariant=(
            "A fact that the ELF gABI defines the same way for every machine is "
            "read on every machine. Shared storage of exported data was read "
            "only on 64-bit x86, so a split alias in a 32-bit library was "
            "called COMPATIBLE."
        ),
        fixed_by=(2426,),
        seed_tests=("tests/test_elf_object_alias_storage.py",),
        axes={
            "machine": ("x86_64", "x32", "i386", "arm", "aarch64", "ppc64", "s390"),
            "byte_order": ("little", "big"),
            "osabi": ("sysv", "linux", "other"),
        },
    ),
    BugClass(
        id="extraction.known_build_option_not_told_to_debug_reader",
        invariant=(
            "A build option the dump was given limits what its debug reader may "
            "infer. Clang never writes -fpack-struct, so a packed record with "
            "well-placed members was given a natural alignment that replaced "
            "the one measured from the headers."
        ),
        fixed_by=(2426,),
        seed_tests=("tests/test_dwarf_record_alignment_integration.py",),
        axes={
            "compiler": ("gcc", "clang"),
            "options": ("packed", "packed last", "cancelled", "none"),
        },
    ),
    BugClass(
        id="compare.bare_alias_pairs_two_typedefs",
        invariant=(
            "Two sides are compared by one typedef, not by one bare name. A new "
            "std header made another class's `pointer` the one kept, and the "
            "pair read as a handle whose type changed."
        ),
        fixed_by=(2426,),
        seed_tests=("tests/test_pattern_verdicts.py",),
        axes={
            "qualified_names": ("both sides", "old only", "new only"),
            "typedef": ("changed", "added", "replaced", "unchanged"),
        },
    ),
    BugClass(
        id="extraction.fact_of_one_source_dropped_beside_another",
        invariant=(
            "A fact only the debug information states reaches the declaration "
            "when headers are given too. The slot of a virtual did not, so a "
            "method moved by its base's layout was never named."
        ),
        fixed_by=(2426,),
        seed_tests=(
            "tests/test_header_vtable_slots.py",
            "tests/test_vtable_inherited_destructor_slot.py",
        ),
        axes={
            "frontend": ("castxml", "clang"),
            "moved_by": ("primary base", "declaration order", "base method", "none"),
        },
    ),
    BugClass(
        id="extraction.one_of_two_spellings_read",
        invariant=(
            "A fact the file format can state in two ways is read from both. "
            "DT_SYMBOLIC was ignored, so -Bsymbolic with --disable-new-dtags, "
            "conda-forge's default, was not reported."
        ),
        fixed_by=(2426,),
        seed_tests=("tests/test_elf_legacy_dynamic_tags.py",),
        axes={
            "fact": ("symbolic", "bind now", "text relocations"),
            "dtags": ("new", "old"),
        },
    ),
    BugClass(
        id="extraction.compatibility_shim_adds_declarations",
        invariant=(
            "Source put ahead of a header changes how it parses, never what it "
            "declares. Including c++config.h for GCC 16 added its functions to "
            "every header."
        ),
        fixed_by=(2426,),
        seed_tests=("tests/test_castxml_header_compat.py",),
        axes={"gcc": (13, 15, 16, 17), "std": ("c", 11, 17, 20, 23, 26)},
    ),
    BugClass(
        id="extraction.compiler_identity_includes_its_install_path",
        invariant=(
            "A plugin belongs to a compiler build, wherever that is installed. "
            "conda-forge rewrites the prefix in the plugin headers only, so GCC "
            "refused every plugin built against them."
        ),
        fixed_by=(2426,),
        seed_tests=("tests/test_native_gcc_workflow.py",),
        axes={"difference": ("path", "option value", "option")},
    ),
    BugClass(
        id="extraction.declared_entity_dropped_with_its_definition",
        invariant=(
            "An entity that debug information only declares is present with its "
            "contents unknown. An enum whose definition left the binary read as "
            "a removed type; a definition, wherever it stands, still wins."
        ),
        fixed_by=(2426,),
        seed_tests=("tests/test_dwarf_opaque_enum.py",),
        axes={
            "units": ("defined", "declared", "declared then defined", "both"),
            "compiler": ("gcc", "clang"),
        },
    ),
    BugClass(
        id="abiforge.absent_attribute_read_as_absent_entity",
        invariant=(
            "An attribute that a member does not state is a value of that member, "
            "not a missing member. A plain field that becomes a bit-field changed "
            "its width, and the verifier refused that true report as "
            "'present on one side only'. Nor does an equal measurement refute a "
            "parameter change whose export was renamed."
        ),
        fixed_by=(2426,),
        seed_tests=("tests/test_abiforge_claim_verifier.py",),
        axes={
            "old_width": ("absent", "one", "eight"),
            "new_width": ("absent", "one", "eight"),
            "member": ("present", "missing"),
            "list": ("closed", "open"),
        },
    ),
    BugClass(
        id="abiforge.coverage_floor_left_to_the_draw",
        invariant=(
            "A kind the nightly tier must reach is reached under every seed. A "
            "floor over randomly drawn cells is met by adding a fixed cell for "
            "each kind drawn too rarely, never by hoping for the seed."
        ),
        fixed_by=(2424,),
        seed_tests=("tests/test_edit_corpus_floor_guards.py",),
    ),
    BugClass(
        id="abiforge.expectation.secondary_effect_of_an_edit",
        invariant=(
            "An edit licenses every fact it changes in the compiled binary, read "
            "from the binary itself: a retyped object can also lose alignment, "
            "and its report is then expected, not surprising."
        ),
        fixed_by=(2424,),
        seed_tests=("tests/test_abiforge_binary_licence.py",),
    ),
    BugClass(
        id="extraction.slot_spelling_differs_from_its_record",
        invariant=(
            "A slot names the record its compiler resolved it to, also where the "
            "record states defaulted template arguments the slot leaves out. "
            "Dependency scoping searched for the record's name in the slot's text "
            "and dropped std::vector<int, std::allocator<int>> from a public "
            "vector<int> member."
        ),
        fixed_by=(2426,),
        seed_tests=(
            "tests/test_resolved_slot_dependency_retention.py",
            "tests/test_type_spelling_resolve.py",
            "tests/test_knowledge_hazards_integration.py",
        ),
        axes={
            "slot": ("return", "parameter", "variable", "field"),
            "identity": ("recorded", "absent", "empty", "another record"),
        },
    ),
    BugClass(
        id="storage.stored_default_read_as_observed_after_reader_learned_it",
        invariant=(
            "When a reader starts to observe a fact, the value older snapshots "
            "stored in its place loads as unknown. Destructors stored as "
            "noexcept=False compared with the later deduced True as an added "
            "noexcept nobody wrote."
        ),
        fixed_by=(2426,),
        seed_tests=("tests/test_destructor_noexcept_migration.py",),
        axes={
            "producer": ("clang", "hybrid", "castxml", "gcc"),
            "stored": ("false", "true"),
            "reader": ("before", "after"),
        },
    ),
    BugClass(
        id="extract.export_kind_depends_on_dump_route",
        invariant=(
            "Every dump route of one image holds an export as the same kind of "
            "declaration, code or data, and a stored snapshot of any age agrees. "
            "The header-free Mach-O route held vtables and typeinfo as functions."
        ),
        fixed_by=(2426,),
        seed_tests=("tests/test_macho_data_exports_are_variables.py",),
        axes={
            "route": ("extractor", "dumper", "cli"),
            "operand": ("live", "stored", "older"),
            "section": ("text", "text const", "data const", "data"),
        },
    ),
)
