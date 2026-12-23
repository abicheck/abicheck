"""Bug classes: L4 source evidence, debug-format intake and scan inputs."""

from __future__ import annotations

from .bug_class_schema import BugClass

SOURCE_EVIDENCE_BUG_CLASSES: tuple[BugClass, ...] = (
    BugClass(
        id="identity.per_use_ast_state_hashed_as_definition",
        invariant=(
            "A definition's fingerprint is a function of its text. What a "
            "compiler adds to the node because this translation unit used the "
            "entity (implicit members, synthesized bodies, computed exception "
            "specifications, nested instantiations) never enters it, so one "
            "header compiled into any two units is one definition, and a "
            "macro that changes the text is still a conflict. Instance: a "
            "class whose constructor one unit defines read as an "
            "odr_type_variant."
        ),
        fixed_by=(2400,),
        seed_tests=("tests/test_record_fingerprint_per_tu.py",),
        axes={
            "frontend": ("clang",),
            "record shape": (
                "user constructor",
                "user destructor",
                "defaulted members",
                "virtual",
                "member templates",
                "nested",
                "union",
                "closure",
                "defaulted comparison",
            ),
        },
    ),
)
