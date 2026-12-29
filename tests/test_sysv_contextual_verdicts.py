# SPDX-License-Identifier: Apache-2.0
"""Check verdicts against independent contextual controls in the SysV inventory."""

from __future__ import annotations

import json
from itertools import product
from pathlib import Path

import pytest

from abicheck.model.elf_facts import ElfImport, ElfMetadata
from abiforge.checkers.sysv_contextual import _artifact_facts
from abiforge.model.sysv_contextual import observation
from abiforge.model.sysv_contextual_contracts import CONTEXT_RULES, Outcome
from abiforge.model.sysv_contextual_scenarios import (
    Fact,
    Scenario,
    evaluate_scenario,
    parse_contract,
)

_ROOT = Path(__file__).resolve().parents[1]

# The shared facts describe the fixed experiment. Only the facts in the
# last two mappings differ between the measured contexts. Case order does
# not encode the expected outcome; that comes from the checked-in traces.
_RESOLUTION = {"affected_reference_resolved": True, "observes_binding": True}
_RESCUED = {
    "eligible_rescue_at_resolution": True,
    "rescue_changes_observed_contract": False,
}
_NO_RESCUE = {"eligible_rescue_at_resolution": False}
_PLT = {"initializer_uses_affected_reference": True}
_BLAZY = {"competitor_wins_first_lazy_binding": True}
_ALREADY_BOUND = {"competitor_wins_first_lazy_binding": False}
_PEER = {"lookup_reaches_affected_copy": True}
_SHARED = {"providers_share_namespace": True}
_ISOLATED = {"providers_share_namespace": False}
_PREEMPTS = {"third_provider_preempts_guard": True}
_NO_PREEMPTION = {"third_provider_preempts_guard": False}
_OBSERVES_RESIDENCY = {"provider_residency_observed": True}
_CLOSE = {"last_close_before_worker_exit": True, "replacement_nodelete": False}
_PINNED = {"host_pins_provider": True}
_UNPINNED = {"host_pins_provider": False}

_CONTROLS = {
    "cxx-local-nested-vtt-routes": (
        {"observes_affected_dispatch_or_layout": True},
        {
            "construct-M-as-base-of-D": {"route_uses_changed_vtt_entry": True},
            "construct-M-directly": {"route_uses_changed_vtt_entry": False},
        },
    ),
    "template-static-namespace-sharing": (
        _PEER,
        {"weak-unique-same": _SHARED, "weak-unique-separate": _ISOLATED},
    ),
    "hidden-static-guard-exception-retry": (
        {"guard_retried": True},
        {
            "seal-succeeds": {"initializer_throws": False},
            "seal-throws": {"initializer_throws": True},
        },
    ),
    "hidden-static-guard-concurrent-publication": (
        {"caller_observes_early_result": True},
        {
            "bypass-overlap": {"guard_calls_overlap": True},
            "bypass-serial": {"guard_calls_overlap": False},
        },
    ),
    "hidden-static-guard-abort-with-waiter": (
        {},
        {
            "seal-succeeds": {"initializer_throws": False},
            "seal-throws": {
                "initializer_throws": True,
                "waiter_overlaps_failure": True,
            },
        },
    ),
    "hidden-static-guard-repeated-abort-with-waiters": (
        {"multiple_waiters": True, "retries_observed": True},
        {
            "seal-0-failures": {"initializer_fails_repeatedly": False},
            "seal-2-failures": {"initializer_fails_repeatedly": True},
        },
    ),
    "hidden-static-guard-cross-slot-reentry": (
        {"common_barrier_active": True},
        {
            "global-peer-0": {"callback_reenters_other_slot": True},
            "global-same-0": {"callback_reenters_other_slot": False},
        },
    ),
    "weak-static-guard-load-scope": (
        {},
        {
            "global/load-left/left-first": {
                "guard_binding_selects_different_storage": False
            },
            "local/load-left/left-first": {
                "guard_binding_selects_different_storage": True
            },
        },
    ),
    "mixed-static-guard-load-scope": (
        {},
        {
            "global/load-left/left-first": {
                "guard_binding_selects_different_storage": False
            },
            "local/load-left/left-first": {
                "guard_binding_selects_different_storage": True
            },
        },
    ),
    "static-guard-third-provider-preemption": (
        {},
        {
            "global/load-left/left-first/guards/third": _PREEMPTS,
            "local/load-left/left-first/guards/third": _NO_PREEMPTION,
        },
    ),
    "static-guard-late-third-provider-preemption": (
        {},
        {
            "global/load-left/left-first/guards/third/between": _PREEMPTS,
            "global/load-left/left-first/guards/third/late": _NO_PREEMPTION,
        },
    ),
    "static-guard-late-plt-initializer-preemption": (
        _PLT,
        {"lazy-warm/global": _ALREADY_BOUND, "lazy-cold/global": _BLAZY},
    ),
    "static-guard-versioned-late-plt-preemption": (
        _PLT,
        {
            "matching-global-lazy-cold": _BLAZY,
            "matching-global-lazy-warm": _ALREADY_BOUND,
        },
    ),
    "static-guard-concurrent-versioned-plt-retry": (
        {"waiter_overlaps_failure": True, "retry_uses_affected_reference": True},
        {
            "dual-global-lazy-cold-throws": _BLAZY,
            "dual-global-now-throws": _ALREADY_BOUND,
        },
    ),
    "static-guard-needed-version-symbol-resolution": (
        _RESOLUTION,
        {"hole-lazy-after": _RESCUED, "hole-lazy-none": _NO_RESCUE},
    ),
    "static-guard-unversioned-needed-fallback": (
        {},
        {
            "consumer-with-SEED_1-need": {
                "loaded_dependent_requires_missing_version": True
            },
            "unversioned-consumer": {
                "loaded_dependent_requires_missing_version": False
            },
        },
    ),
    "static-guard-transitive-version-needs-only-provider": (
        _RESOLUTION,
        {
            "global-AUX_1-definition-preloaded": _RESCUED,
            "no-global-definition": _NO_RESCUE,
        },
    ),
    "static-guard-weak-import-with-version-need": (
        _RESOLUTION,
        {
            "removed/weak-need-weak-import/none": _NO_RESCUE,
            "removed/weak-need-weak-import/rescue": _RESCUED,
        },
    ),
    "static-guard-namespace-sharing": (
        _PEER,
        {"local-same-left-first": _SHARED, "local-separate-left-first": _ISOLATED},
    ),
    "template-static-gnu-unique-lookup-retention": (
        _OBSERVES_RESIDENCY | {"replacement_pinned": False},
        {
            "weak-load-only": {"gnu_unique_resolved_before_last_close": False},
            "weak-lookup": {"gnu_unique_resolved_before_last_close": True},
        },
    ),
    "hidden-dynamic-cast": (
        {},
        {
            "target-Left": {"requires_cast_to_affected_target": False},
            "target-Right": {"requires_cast_to_affected_target": True},
        },
    ),
    "hidden-exception-selection": (
        {"old_exception_accepted": True},
        {
            "both-public-failures-accepted": {"new_exception_accepted": True},
            "only-Failure-accepted": {"new_exception_accepted": False},
        },
    ),
    "hidden-unwind-cleanup": (
        {},
        {
            "token-and-call-count": {"requires_callback_during_unwind": False},
            "unwinding-required": {"requires_callback_during_unwind": True},
        },
    ),
    "hidden-exception-retention": (
        {"observes_exception_destruction": True},
        {
            "selector-0": {"uses_affected_selector": True},
            "selector-1": {"uses_affected_selector": False},
        },
    ),
    "hidden-exception-destruction-thread": (
        {"observes_destruction_thread": True},
        {
            "worker-and-main-drain-separately": {"destruction_thread_changes": True},
            "worker-performs-both-drains": {"destruction_thread_changes": False},
        },
    ),
    "hidden-exception-provider-unload": (
        {"last_close_during_exception_lifetime": True, "replacement_nodelete": False},
        {"loader-pins-provider": _PINNED, "ordinary-open": _UNPINNED},
    ),
    "hidden-placement-cleanup": (
        {"observes_cleanup_action": True},
        {
            "owned-object": {"destroys_placement_object": False},
            "placement-object": {"destroys_placement_object": True},
        },
    ),
    "hidden-virtual-deallocation": (
        {"observes_deallocation_timing": True},
        {
            "owned-object": {"virtual_deletion_reaches_deallocator": True},
            "placement-object": {"virtual_deletion_reaches_deallocator": False},
        },
    ),
    "hidden-tls-thread-exit-callback": (
        {"observes_teardown_callback": True},
        {
            "callback-registered": {"nonnull_teardown_callback_registered": True},
            "null-callback": {"nonnull_teardown_callback_registered": False},
        },
    ),
    "tls-initializer-weak-first-access": (
        {},
        {
            "provider-access-before-weak-read": {
                "weak_read_precedes_provider_initialization": False
            },
            "weak-read-first": {"weak_read_precedes_provider_initialization": True},
        },
    ),
    "elf-tls-weak-version-need-lifecycle": (
        {"uses_affected_versioned_initializer": True},
        {
            "TLS_INIT_1-only": {
                "alternate_initializer_already_registered_teardown": False
            },
            "initialize-with-TLS_INIT_2-before-TLS_INIT_1": {
                "alternate_initializer_already_registered_teardown": True
            },
        },
    ),
    "elf-tls-dlopen-scope-and-promotion": (
        {"observes_tls_identity_or_value": True},
        {
            "early": {"competing_tls_visible_at_relocation": True},
            "late": {"competing_tls_visible_at_relocation": False},
        },
    ),
    "elf-tls-dlmopen-namespace-isolation": (
        {"observes_tls_identity_or_value": True},
        {
            "new-isolated": _ISOLATED,
            "new-shared": _SHARED | {"competing_tls_wins_in_one_build": True},
        },
    ),
    "hidden-tls-pending-dlclose": (
        _OBSERVES_RESIDENCY | _CLOSE,
        {
            "extra-reference-held-through-join": _PINNED,
            "last-reference-dropped-while-alive": _UNPINNED,
        },
    ),
    "hidden-tls-dlmopen-close-and-reload": (
        _CLOSE | {"provider_loaded_in_new_namespace": True},
        {"ordinary-open": _UNPINNED, "runtime-nodelete": _PINNED},
    ),
    "hidden-tls-two-worker-close-and-reload": (
        _CLOSE | _UNPINNED | _OBSERVES_RESIDENCY | {"observes_worker_callback": True},
        {
            "first-first-with-null-second-callback": {
                "first_worker_exits_first": True,
                "second_callback_present": False,
            },
            "second-first-with-null-second-callback": {
                "first_worker_exits_first": False,
                "second_callback_present": False,
            },
            "second-first-with-two-callbacks": {
                "first_worker_exits_first": False,
                "second_callback_present": True,
            },
        },
    ),
    "hidden-cross-dso-tls-destructor-membership": (
        {"observes_teardown_callback": True},
        {
            "callback-on-both-dsos": {"local_teardown_callback_supplied": True},
            "callback-on-right-dso-only": {"local_teardown_callback_supplied": False},
        },
    ),
    "hidden-cross-dso-tls-destructor-order": (
        {"both_registrations_on_same_thread": True, "observes_teardown_order": True},
        {
            "no-prior-initialization": {"provider_tls_preinitialized": False},
            "right-provider-primed": {"provider_tls_preinitialized": True},
        },
    ),
}


def _traces() -> dict:
    return json.loads(
        (_ROOT / "research/standard-space/two-build-evidence.json").read_text()
    )["external_context_traces"]


def _expected(trace: dict) -> dict[str, bool]:
    if "runs" in trace:
        return {key: not val["compatible"] for key, val in trace["runs"].items()}
    rows = trace.get("contexts", trace.get("scopes"))
    if isinstance(rows, list):
        return {"/".join(row["arguments"]): row["changed"] for row in rows}
    return {
        key: row.get("changed", row.get("compatibility_changed"))
        for key, row in rows.items()
    }


def test_every_contextual_class_has_verdict_controls() -> None:
    assert set(CONTEXT_RULES) == set(_CONTROLS) == set(_traces())


@pytest.mark.parametrize("check", _CONTROLS)
def test_contextual_verdicts_match_native_controls(check: str) -> None:
    fixed, scenarios = _CONTROLS[check]
    target = observation(
        check, "provider", "subject", "old", "new", "condition", "fact"
    )
    rule = CONTEXT_RULES[check]
    expected = _expected(_traces()[check])
    assert scenarios.keys() == expected.keys()
    assert set(expected.values()) == {True, False}
    for name, facts in scenarios.items():
        verdict = evaluate_scenario(
            target, Scenario(name, check, "provider", "subject", fixed | facts), {}
        )
        assert verdict.outcome == (
            Outcome.BREAKING if expected[name] else Outcome.COMPATIBLE
        )
        assert not verdict.missing_facts
    assert rule.evaluate({}) == (Outcome.UNKNOWN, tuple(sorted(rule.facts)))


@pytest.mark.parametrize("check", CONTEXT_RULES)
def test_contextual_rules_never_prove_conflicting_verdicts(check: str) -> None:
    rule = CONTEXT_RULES[check]
    keys = sorted(rule.facts)
    complete = {}
    for values in product((False, True), repeat=len(keys)):
        assignment = dict(zip(keys, values, strict=True))
        breaks = any(
            all(assignment[key] == value for key, value in clause)
            for clause in rule.breaking
        )
        compatible = any(
            all(assignment[key] == value for key, value in clause)
            for clause in rule.compatible
        )
        assert not (breaks and compatible)
        complete[values] = (
            Outcome.BREAKING
            if breaks
            else Outcome.COMPATIBLE
            if compatible
            else Outcome.UNKNOWN
        )
    for partial in product((False, True, None), repeat=len(keys)):
        given = {
            key: value
            for key, value in zip(keys, partial, strict=True)
            if value is not None
        }
        outcome, missing = rule.evaluate(given)
        assert not set(missing) & given.keys()
        if outcome is not Outcome.UNKNOWN:
            assert all(
                result is outcome
                for values, result in complete.items()
                if all(
                    known is None or known is actual
                    for known, actual in zip(partial, values, strict=True)
                )
            )


def test_native_facts_discharge_a_pinning_condition_and_cannot_be_overridden() -> None:
    check = "hidden-tls-pending-dlclose"
    finding = observation(
        check, "provider", "arm", "registered", "omitted", "close", "pin"
    )
    scenario = Scenario("declared", check, "provider", "arm", {})
    facts = _artifact_facts(
        finding,
        scenario,
        {"provider": ElfMetadata(dynamic_flags=frozenset({"NODELETE"}))},
    )
    assert facts == {"replacement_nodelete": Fact(True, "replacement ELF DT_FLAGS_1")}
    assert evaluate_scenario(finding, scenario, facts).outcome is Outcome.COMPATIBLE
    with pytest.raises(ValueError, match="contradicts"):
        evaluate_scenario(
            finding,
            Scenario("bad", check, "provider", "arm", {"replacement_nodelete": False}),
            facts,
        )
    assert _artifact_facts(finding, scenario, {"provider": ElfMetadata()}) == {}


def test_loaded_dependent_and_elf_needs_discharge_version_condition() -> None:
    check = "static-guard-unversioned-needed-fallback"
    finding = observation(
        check, "provider", "entry@V1", "unversioned", "missing version", "load", "need"
    )
    scenario = Scenario("declared", check, "provider", "entry@V1", {}, ("app",))
    provider = ElfMetadata(soname="lib.so", versions_defined=["V2"])
    app = ElfMetadata(
        needed=["lib.so"],
        strong_version_needs={("lib.so", "V1")},
        imports=[ElfImport("entry", version="V1", version_soname="lib.so")],
    )
    build = {"provider": provider, "app": app}
    facts = _artifact_facts(finding, scenario, build)
    assert evaluate_scenario(finding, scenario, facts).outcome is Outcome.BREAKING
    duplicate_soname = build | {"another": ElfMetadata(soname="lib.so")}
    assert not _artifact_facts(finding, scenario, duplicate_soname)


def test_contract_rejects_truthy_non_booleans_and_unrecognized_facts() -> None:
    row = {
        "name": "required",
        "check": "hidden-dynamic-cast",
        "component": "provider",
        "subject": "entry",
    }
    assert parse_contract(
        {
            "version": 1,
            "scenarios": [row | {"facts": {"requires_cast_to_affected_target": False}}],
        }
    )[0].facts == {
        "requires_cast_to_affected_target": False,
    }
    with pytest.raises(ValueError, match="booleans"):
        parse_contract(
            {
                "version": 1,
                "scenarios": [
                    row | {"facts": {"requires_cast_to_affected_target": "false"}}
                ],
            }
        )
    with pytest.raises(ValueError, match="unknown facts"):
        parse_contract(
            {"version": 1, "scenarios": [row | {"facts": {"right_type": True}}]}
        )
