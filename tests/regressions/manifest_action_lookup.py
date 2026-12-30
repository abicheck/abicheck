"""Regression contracts for the Action's base-artifact lookup outcomes."""

from __future__ import annotations

from .bug_class_schema import BugClass

__all__ = ["ACTION_LOOKUP_BUG_CLASSES"]

ACTION_LOOKUP_BUG_CLASSES: tuple[BugClass, ...] = (
    BugClass(
        id="action.merge_queue_base_build_ignored",
        invariant=(
            "A merge_group build for the exact base commit and target queue "
            "can supply an ordinary artifact or keep the lookup pending. "
            "It cannot publish a main snapshot."
        ),
        fixed_by=(2464,),
        seed_tests=(
            "tests/test_action_fetch_base_artifact.py",
            "tests/test_action_main_snapshot.py",
        ),
        public_surfaces=("github-action",),
        axes={
            "producer-event": ("merge_group", "push", "pull_request"),
            "queue-target": ("exact", "nested", "sibling", "absent"),
            "publication": ("uploaded", "in-progress"),
        },
    ),
    BugClass(
        id="action.stacked_pr_base_is_a_temporary_merge_commit",
        invariant=(
            "At every level of a stack, the base is the commit of the stack's "
            "target branch that the whole stack is merged onto. It is never "
            "the merge commit of the pull request below, whatever the target "
            "branch gained since, and a failed lookup is lookup_failed."
        ),
        fixed_by=(2473,),
        seed_tests=("tests/test_action_stacked_base.py",),
        public_surfaces=("github-action",),
        axes={
            "stack-level": ("1", "2", "3", "5"),
            "target-branch": ("unchanged", "moved", "lower-pr-landed"),
            "action": ("fetch-base-artifact", "fetch-main-snapshot"),
            "lookup": ("ok", "compare-failed", "commits-failed", "no-base"),
        },
    ),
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
    BugClass(
        id="action.event_base_read_as_the_merged_base",
        invariant=(
            "On a pull request the base is the first parent of the merge "
            "commit that was checked out, whatever older base the event "
            "still states, and a checkout whose second parent is not the "
            "pull request head is refused."
        ),
        fixed_by=(2449,),
        seed_tests=("tests/test_action_check_libraries.py",),
        public_surfaces=("github-action",),
        axes={
            "event-base": ("current", "one-behind", "two-behind"),
            "checkout": ("merge", "pr-head", "base", "other-merge", "swapped"),
        },
    ),
)
