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
    BugClass(
        id="cache.key_input_walk_without_a_bound",
        invariant=(
            "A cache key that hashes a directory tree refuses a tree it cannot "
            "finish or must not touch (the root of a running system, a kernel "
            "virtual filesystem, more files than the limit), and a refusal "
            "means no caching: nothing is stored or served for a dump with an "
            "input the key did not see. Instance: --sysroot / hashed /proc and "
            "hung."
        ),
        fixed_by=(2400,),
        seed_tests=("tests/test_cache_tree_bounds.py",),
        axes={
            "input": ("sysroot", "-isysroot", "-I", "CPATH"),
            "root": ("/", "alias of /", "chroot", "virtual filesystem", "over limit"),
        },
    ),
)
