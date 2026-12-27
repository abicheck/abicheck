# SPDX-License-Identifier: Apache-2.0
"""Bug classes found by holding reports to independent measurements (abiforge)."""

from __future__ import annotations

from .bug_class_schema import BugClass

CLAIM_VERIFICATION_BUG_CLASSES = (
    BugClass(
        id="classification.type_property_ignored_beyond_a_size",
        invariant=(
            "Whether two integer types read a slot alike depends on their sign "
            "at every width. A property that decides the answer for a small "
            "type is not dropped for a wide one."
        ),
        fixed_by=(2433,),
        seed_tests=("tests/test_abi_fundamental.py", "tests/test_scalar_slot_rule.py"),
        public_surfaces=("cli",),
        axes={
            "width": ("1 byte", "2 bytes", "4 bytes", "8 bytes", "16 bytes"),
            "carrier": ("parameter", "return", "field", "variable"),
            "direction": ("signed to unsigned", "unsigned to signed"),
        },
    ),
    BugClass(
        id="classification.slot_rule_stops_at_a_derivation",
        invariant=(
            "Whether an old binary reads two types alike does not depend on "
            "where the changed scalar is. The rule for a direct parameter or "
            "field also decides a pointee, a referent, an array element and a "
            "callback's arguments and result, in every scope."
        ),
        fixed_by=(2438,),
        seed_tests=("tests/test_scalar_slot_rule.py", "tests/test_slot_reading.py"),
        public_surfaces=("cli",),
        axes={
            "derivation": ("none", "pointer", "reference", "array", "callback"),
            "carrier": ("parameter", "return", "field", "variable"),
            "difference": ("name only", "sign", "size"),
            "language": ("C", "C++ file scope", "C++ namespace"),
        },
    ),
    BugClass(
        id="classification.redundancy_absorbs_independent_edit",
        invariant=(
            "A finding is folded under a changed root type only when that "
            "type's own edit explains it: the old and new spellings are equal "
            "once the root's name is abstracted. Naming the root on both sides "
            "is not enough. A pointer level, an extra parameter or another "
            "type changed beside it is a second edit and stays reported."
        ),
        fixed_by=(2409,),
        seed_tests=("tests/test_root_type_matching.py",),
        axes={
            "second_edit": ("pointer level", "arity", "other parameter type"),
            "carrier": ("parameter list", "typedef"),
        },
    ),
    BugClass(
        id="compare.export_listed_on_both_sides_read_as_changed",
        invariant=(
            "A symbol both export tables list is neither added nor removed, "
            "whichever of its aliases or metadata records a snapshot happens "
            "to describe. An export one table lacks is still reported."
        ),
        fixed_by=(2409,),
        seed_tests=("tests/test_cxx_artifact_export_pairing.py",),
        public_surfaces=("cli",),
        axes={
            "artifact": ("constructor variant", "vtable", "typeinfo", "VTT"),
            "producer": ("g++", "clang++"),
            "direction": ("added", "removed"),
            "evidence": ("debug", "stripped"),
        },
    ),
    BugClass(
        id="classification.recovered_fact_overrides_decided_one",
        invariant=(
            "A pass that recovers facts another stage could not see never "
            "re-adds a finding that stage saw and decided. The verdict is the "
            "same for live operands and for stored snapshots of deleted files."
        ),
        fixed_by=(2409,),
        seed_tests=("tests/test_cxx_artifact_export_pairing.py",),
        public_surfaces=("cli",),
        axes={
            "definition": ("inline", "out of line"),
            "operands": ("live", "stored"),
        },
    ),
    BugClass(
        id="compare.unprovable_state_reported_as_transition",
        invariant=(
            "A change from one state to another is reported only when the "
            "evidence establishes the state on both sides. A side whose "
            "layout fits either state is declined, not read as the default. "
            "An enum that debug information only declares has not lost its "
            "enumerators, and an instantiation with one more argument does "
            "not say that the new parameter has no default."
        ),
        fixed_by=(2409,),
        seed_tests=(
            "tests/test_record_packing_proof.py",
            "tests/test_dwarf_opaque_enum.py",
            "tests/test_mandatory_template_param_added.py",
        ),
        public_surfaces=("python-api", "cli"),
        axes={
            "member_order": ("char, short and int in all six orders",),
            "packing": ("none", "one side", "both sides"),
            "producer": ("gcc", "clang"),
            "enumerators": ("listed", "listed by one unit", "declared", "none"),
            "operands": ("live", "stored"),
        },
    ),
    BugClass(
        id="policy.same_client_failure_scored_by_the_carrier",
        invariant=(
            "Two edits that make an existing client read the same value "
            "wrongly get the same verdict, whichever declaration carries the "
            "type. A sign change was BREAKING on a parameter and on a field, "
            "and only a source break on a scoped enum's underlying type."
        ),
        fixed_by=(2432,),
        seed_tests=("tests/unit/compare/test_enum_underlying_size.py",),
        public_surfaces=("python-api",),
        axes={
            "carrier": ("enum", "parameter", "field"),
            "width": ("1 byte", "2 bytes", "4 bytes"),
            "direction": ("signed to unsigned", "unsigned to signed"),
        },
    ),
)
