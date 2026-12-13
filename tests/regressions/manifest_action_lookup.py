"""Regression contracts for the Action's base-artifact lookup outcomes."""

from __future__ import annotations

from .bug_class_schema import BugClass

__all__ = ["ACTION_LOOKUP_BUG_CLASSES"]

ACTION_LOOKUP_BUG_CLASSES: tuple[BugClass, ...] = (
    BugClass(
        id="action.other_commit_artifact_read_as_untrusted_base",
        invariant=(
            "A same-named artifact whose producer run built a different "
            "commit than the base never decides the base lookup's outcome: "
            "with no trusted run for the base it is base_not_snapshotted, "
            "with a published trusted run it is snapshot_missing, and only "
            "an artifact naming the base's SHA (or no SHA) from an "
            "unconfirmed run is untrusted_source."
        ),
        fixed_by=(2337,),
        seed_tests=("tests/test_action_fetch_base_artifact_policy.py",),
        public_surfaces=("github-action",),
        axes={
            "producer-commit": ("other", "other-uppercase", "base", "absent"),
            "base-runs": ("none", "trusted-published"),
        },
    ),
)
