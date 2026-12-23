# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The closing Coverage and Gate blocks of the aggregate text report."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .contracts import CoverageStatus
from .expected_targets import OnUnexpectedTarget

if TYPE_CHECKING:
    from .fold import AggregateResult

__all__ = ["render_coverage_and_gate_lines"]


def render_coverage_and_gate_lines(result: AggregateResult) -> list[str]:
    """The closing Coverage: and Gate: blocks."""
    out: list[str] = []
    out.append("Coverage:")
    if result.coverage is CoverageStatus.COMPLETE:
        out.append("  Complete — every required target was analyzed.")
    elif result.nothing_analyzed:
        out.append("  Empty — no report was analyzed, so nothing was compared.")
    else:
        missing = ", ".join(result.missing_required) or "(none)"
        gated = "" if result.coverage_blocking else " (advisory)"
        out.append(f"  Incomplete — required target(s) unknown: {missing}.{gated}")

    out.append("Gate:")
    if result.passed:
        # Deliberately does NOT claim "coverage complete": under
        # --on-missing-required warn a required gap is reported above but
        # does not fail the gate, so a passing result can still have an
        # (advisory) coverage gap.
        out.append(
            "  Passed — no gate-blocking findings under the configured policies."
        )
    else:
        blockers = ", ".join(result.blocking_targets) or "(none)"
        parts = [f"exit {result.exit_code()}"]
        if result.blocking_targets:
            parts.append(f"blocking: {blockers}")
        if result.coverage_blocking:
            parts.append(
                "no comparison completed"
                if result.nothing_analyzed
                else "required coverage incomplete"
            )
        if (
            result.on_unexpected_target is OnUnexpectedTarget.FAIL
            and result.unexpected_targets
        ):
            ids = ", ".join(t.target_id for t in result.unexpected_targets)
            parts.append(f"unexpected target(s) present: {ids}")
        out.append("  Failed — " + "; ".join(parts) + ".")

    return out
