# SPDX-License-Identifier: Apache-2.0
"""Decide bounded contextual checks from explicit deployment facts."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from itertools import product

Literal = tuple[str, bool]
Clause = tuple[Literal, ...]


class Outcome(StrEnum):
    BREAKING = "breaking"
    COMPATIBLE = "compatible"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Rule:
    breaking: tuple[Clause, ...]
    compatible: tuple[Clause, ...]

    @property
    def facts(self) -> frozenset[str]:
        return frozenset(
            fact for clause in (*self.breaking, *self.compatible) for fact, _ in clause
        )

    def evaluate(self, given: Mapping[str, bool]) -> tuple[Outcome, tuple[str, ...]]:
        extra = given.keys() - self.facts
        if extra:
            raise ValueError(f"unknown facts: {', '.join(sorted(extra))}")
        for outcome, clauses in (
            (Outcome.BREAKING, self.breaking),
            (Outcome.COMPATIBLE, self.compatible),
        ):
            if any(
                all(given.get(key) is value for key, value in clause)
                for clause in clauses
            ):
                return outcome, ()
        # Facts in already-contradicted clauses cannot help resolve the result.
        needed = {
            key
            for clause in (*self.breaking, *self.compatible)
            if all(key not in given or given[key] is value for key, value in clause)
            for key, _ in clause
            if key not in given
        }
        return Outcome.UNKNOWN, tuple(sorted(needed))


def _case(*factors: Literal) -> Rule:
    """All factors must hold for this bounded route to cause the change."""
    return Rule((factors,), tuple(((key, not value),) for key, value in factors))


def _when(*facts: str) -> Rule:
    return _case(*((fact, True) for fact in facts))


def _any_case(*clauses: Clause) -> Rule:
    # To exclude every breaking route, exclude at least one term in each.
    safe = tuple(
        product(
            *(tuple((key, not value) for key, value in clause) for clause in clauses)
        )
    )
    return Rule(clauses, safe)


_REFERENCE_RESOLUTION = _any_case(
    (
        ("affected_reference_resolved", True),
        ("observes_binding", True),
        ("eligible_rescue_at_resolution", False),
    ),
    (
        ("affected_reference_resolved", True),
        ("observes_binding", True),
        ("rescue_changes_observed_contract", True),
    ),
)


# Facts are guarantees for the selected subject and declared scenario.
# A false value rules out that fact for the scenario. Missing facts stay open.
# For predicates with more than one way to cause a regression, keep the
# breaking and compatible cases explicit to preserve correlations.
CONTEXT_RULES: dict[str, Rule] = {
    "cxx-local-nested-vtt-routes": _when(
        "route_uses_changed_vtt_entry", "observes_affected_dispatch_or_layout"
    ),
    "template-static-namespace-sharing": _when(
        "providers_share_namespace", "lookup_reaches_affected_copy"
    ),
    "hidden-static-guard-exception-retry": _when("initializer_throws", "guard_retried"),
    "hidden-static-guard-concurrent-publication": _when(
        "guard_calls_overlap", "caller_observes_early_result"
    ),
    "hidden-static-guard-abort-with-waiter": _when(
        "initializer_throws", "waiter_overlaps_failure"
    ),
    "hidden-static-guard-repeated-abort-with-waiters": _when(
        "initializer_fails_repeatedly", "multiple_waiters", "retries_observed"
    ),
    "hidden-static-guard-cross-slot-reentry": _when(
        "callback_reenters_other_slot", "common_barrier_active"
    ),
    "weak-static-guard-load-scope": _when("guard_binding_selects_different_storage"),
    "mixed-static-guard-load-scope": _when("guard_binding_selects_different_storage"),
    "static-guard-third-provider-preemption": _when("third_provider_preempts_guard"),
    "static-guard-late-third-provider-preemption": _when(
        "third_provider_preempts_guard"
    ),
    "static-guard-late-plt-initializer-preemption": _when(
        "initializer_uses_affected_reference", "competitor_wins_first_lazy_binding"
    ),
    "static-guard-versioned-late-plt-preemption": _when(
        "initializer_uses_affected_reference", "competitor_wins_first_lazy_binding"
    ),
    "static-guard-concurrent-versioned-plt-retry": _when(
        "waiter_overlaps_failure",
        "retry_uses_affected_reference",
        "competitor_wins_first_lazy_binding",
    ),
    "static-guard-needed-version-symbol-resolution": _REFERENCE_RESOLUTION,
    "static-guard-unversioned-needed-fallback": _when(
        "loaded_dependent_requires_missing_version"
    ),
    "static-guard-transitive-version-needs-only-provider": _REFERENCE_RESOLUTION,
    "static-guard-weak-import-with-version-need": _REFERENCE_RESOLUTION,
    "static-guard-namespace-sharing": _when(
        "providers_share_namespace", "lookup_reaches_affected_copy"
    ),
    "template-static-gnu-unique-lookup-retention": _case(
        ("gnu_unique_resolved_before_last_close", True),
        ("replacement_pinned", False),
        ("provider_residency_observed", True),
    ),
    "hidden-dynamic-cast": _when("requires_cast_to_affected_target"),
    "hidden-exception-selection": Rule(
        ((("old_exception_accepted", True), ("new_exception_accepted", False)),),
        ((("new_exception_accepted", True),),),
    ),
    "hidden-unwind-cleanup": _when("requires_callback_during_unwind"),
    "hidden-exception-retention": _when(
        "uses_affected_selector", "observes_exception_destruction"
    ),
    "hidden-exception-destruction-thread": _when(
        "destruction_thread_changes", "observes_destruction_thread"
    ),
    "hidden-exception-provider-unload": _case(
        ("last_close_during_exception_lifetime", True),
        ("host_pins_provider", False),
        ("replacement_nodelete", False),
    ),
    "hidden-placement-cleanup": _when(
        "destroys_placement_object", "observes_cleanup_action"
    ),
    "hidden-virtual-deallocation": _when(
        "virtual_deletion_reaches_deallocator", "observes_deallocation_timing"
    ),
    "hidden-tls-thread-exit-callback": _when(
        "nonnull_teardown_callback_registered", "observes_teardown_callback"
    ),
    "tls-initializer-weak-first-access": _when(
        "weak_read_precedes_provider_initialization"
    ),
    "elf-tls-weak-version-need-lifecycle": _case(
        ("uses_affected_versioned_initializer", True),
        ("alternate_initializer_already_registered_teardown", False),
    ),
    "elf-tls-dlopen-scope-and-promotion": _when(
        "competing_tls_visible_at_relocation", "observes_tls_identity_or_value"
    ),
    "elf-tls-dlmopen-namespace-isolation": _when(
        "providers_share_namespace",
        "competing_tls_wins_in_one_build",
        "observes_tls_identity_or_value",
    ),
    "hidden-tls-pending-dlclose": _case(
        ("last_close_before_worker_exit", True),
        ("host_pins_provider", False),
        ("replacement_nodelete", False),
        ("provider_residency_observed", True),
    ),
    "hidden-tls-dlmopen-close-and-reload": _case(
        ("provider_loaded_in_new_namespace", True),
        ("last_close_before_worker_exit", True),
        ("host_pins_provider", False),
        ("replacement_nodelete", False),
    ),
    "hidden-tls-two-worker-close-and-reload": _any_case(
        (("observes_worker_callback", True), ("second_callback_present", True)),
        (
            ("provider_residency_observed", True),
            ("first_worker_exits_first", True),
            ("last_close_before_worker_exit", True),
            ("host_pins_provider", False),
            ("replacement_nodelete", False),
        ),
    ),
    "hidden-cross-dso-tls-destructor-membership": _when(
        "local_teardown_callback_supplied", "observes_teardown_callback"
    ),
    "hidden-cross-dso-tls-destructor-order": _case(
        ("both_registrations_on_same_thread", True),
        ("provider_tls_preinitialized", False),
        ("observes_teardown_order", True),
    ),
}
