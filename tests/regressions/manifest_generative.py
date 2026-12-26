# SPDX-License-Identifier: Apache-2.0
"""Bug classes found by generated edits and by the identity campaign (abiforge)."""

from __future__ import annotations

from .bug_class_schema import BugClass

GENERATIVE_BUG_CLASSES = (
    BugClass(
        id="scoping.visible_template_treated_as_opaque",
        invariant=(
            "A specialization is opaque to consumers only when its template's "
            "definition is not in a public header, or when the header declares "
            "that one specialization without defining it. One they can "
            "instantiate has a layout they compile in, used by pointer or not."
        ),
        fixed_by=(2408,),
        seed_tests=("tests/test_template_visibility.py",),
        public_surfaces=("cli", "python-api"),
        axes={
            "template": ("defined", "declared only", "incomplete specialization"),
            "use": ("pointer", "value"),
        },
    ),
    BugClass(
        id="extraction.unnamed_record_layout_dropped",
        invariant=(
            "The members of an unnamed record belong to the member that "
            "declares it. Any order of theirs that moves an offset is "
            "reported, at any depth, whatever declarator or typedef stands "
            "around it and from every producer. Naming its tag, moving its "
            "header or declaring another unnamed type before it is no change."
        ),
        fixed_by=(2411,),
        seed_tests=(
            "tests/test_unnamed_record_layout.py",
            "tests/test_unnamed_declarations.py",
            "tests/test_unnamed_shape_producers.py",
        ),
        public_surfaces=("cli", "python-api"),
        axes={
            "frontend": ("castxml", "clang"),
            "edit": ("tag", "member", "constant", "declarator", "nothing"),
            "shape": ("named", "cv", "array", "in union", "in struct", "injected"),
            "order": ("all six orders of three members, by offsetof",),
            "evidence": ("debug", "stripped and headers", "stored baseline"),
        },
    ),
    BugClass(
        id="identity.first_definition_of_a_tag_wins",
        invariant=(
            "When debug info defines one record name several times, the answer "
            "does not depend on which definition it lists first, and every "
            "edited definition is reported. The header's layout names the public one. Without a header the report says "
            "that the name is ambiguous."
        ),
        fixed_by=(2411,),
        seed_tests=(
            "tests/test_conflicting_debug_records.py",
            "tests/test_conflicting_record_rounds.py",
        ),
        public_surfaces=("python-api",),
        axes={
            "link_order": ("every order on both sides",),
            "edited": ("public record", "private record", "neither", "both"),
            "later_edit": ("kind", "member type", "size", "member removed"),
            "evidence": ("debug", "debug and headers"),
        },
    ),
    BugClass(
        id="identity.template_switch_read_as_rename",
        invariant=(
            "A declaration that uses another template has not renamed one. A "
            "rename needs the old template gone or the new one new."
        ),
        fixed_by=(2411,),
        seed_tests=("tests/test_template_renames.py",),
        axes={"templates": ("both on both sides", "old one gone", "new one new")},
    ),
    BugClass(
        id="identity.record_removal_hidden_by_homonym",
        invariant=(
            "A record missing on the new side is removed, whatever other "
            "records share its last name. Only member functions of the same "
            "full scope show that it still exists."
        ),
        fixed_by=(2411,),
        seed_tests=("tests/test_record_homonym_removal.py",),
        axes={"records": ("every subset of four names on both sides",)},
    ),
    BugClass(
        id="identity.report_order_follows_checkout_path",
        invariant=(
            "A review group lists its findings, and states its consequence, "
            "in an order that no source directory and no input order changes."
        ),
        fixed_by=(2415,),
        seed_tests=(
            "tests/unit/report/test_review_group_order.py",
            "tests/test_analysis_equivalence.py",
        ),
        axes={"checkout": ("20 directories",), "input order": ("all six",)},
    ),
)
