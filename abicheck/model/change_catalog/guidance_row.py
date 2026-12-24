# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""The row shape shared by the ``guidance_*`` tables (see ``guidance.py``)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ConsumerAction(StrEnum):
    """The step a consumer of the library has to take."""

    #: Rebuilding against the new version is enough; the source still compiles.
    REBUILD = "recompile_and_relink_required"
    #: Built binaries keep working on a stale value until they are recompiled.
    RECOMPILE = "recompile_required"
    #: Rebuilding is not enough: source that uses the entity has to change.
    CHANGE_SOURCE = "source_change_required"
    #: Whether it matters depends on the system the library is deployed to.
    CHECK_DEPLOYMENT = "verify_deployment_compatibility"
    #: Whether it matters depends on how consumer code uses the entity.
    CHECK_USAGE = "verify_consumer_usage"
    #: Compatible, but worth a look.
    REVIEW = "review_recommended"
    #: Nothing to do.
    NONE = "no_action_required"


@dataclass(frozen=True, slots=True)
class Guidance:
    consumer: ConsumerAction
    maintainer: str


#: ``(consumer action, maintainer remedy, kinds)``.
GuidanceRow = tuple[ConsumerAction, str, tuple[str, ...]]
