# SPDX-License-Identifier: Apache-2.0
"""Conditions attached to bounded C++ source observations."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SourceCondition:
    check: str
    before: int
    after: int
    condition: str
    fact: str


SOURCE_CONDITIONS = {
    "guard-seals": (
        SourceCondition(
            "hidden-static-guard-exception-retry",
            0,
            1,
            "The initializer throws and the guarded API is called again.",
            "Whether the initializer throws and another call retries initialization.",
        ),
        SourceCondition(
            "hidden-static-guard-abort-with-waiter",
            0,
            1,
            "The initializer throws while another call is waiting on this guard.",
            "Whether a waiting call overlaps the failed initializer.",
        ),
        SourceCondition(
            "hidden-static-guard-repeated-abort-with-waiters",
            0,
            1,
            "Repeated initializer failures overlap multiple waiters and the caller "
            "observes the retries.",
            "How many calls are waiting and how many consecutive attempts throw.",
        ),
    ),
    "guard-bypasses": (
        SourceCondition(
            "hidden-static-guard-concurrent-publication",
            0,
            1,
            "A second call returns from the new early exit while the first "
            "initialization is still in progress.",
            "Whether calls overlap this initialization.",
        ),
    ),
    "guard-shares-reentry-slot": (
        SourceCondition(
            "hidden-static-guard-cross-slot-reentry",
            0,
            1,
            "A callback re-enters another slot while the common barrier is set.",
            "Whether the callback re-enters and which slot it selects.",
        ),
    ),
    "tls-callback-delivery": (
        SourceCondition(
            "hidden-tls-thread-exit-callback",
            1,
            0,
            "The caller registers a non-null hook and observes its thread-exit delivery.",
            "Whether a non-null thread-exit hook is registered on the exiting thread.",
        ),
    ),
    "tls-registration-enabled": (
        SourceCondition(
            "hidden-tls-pending-dlclose",
            1,
            0,
            "The last ordinary loader reference is released before the worker exits "
            "and the removed registration would have kept the provider loaded.",
            "Whether another loader reference or retention policy pins the DSO until thread exit.",
        ),
        SourceCondition(
            "hidden-tls-dlmopen-close-and-reload",
            1,
            0,
            "A provider in a new namespace loses its last ordinary loader reference "
            "before thread exit and is not independently pinned.",
            "Whether dlmopen or a later operation marks the provider NODELETE.",
        ),
    ),
    "tls-registration-mask": (
        SourceCondition(
            "hidden-tls-two-worker-close-and-reload",
            3,
            1,
            "The second worker loses its teardown registration and the release or "
            "reload outcome depends on that worker still pinning the DSO.",
            "Which worker exits first relative to close/reload and which callbacks are registered.",
        ),
    ),
}
