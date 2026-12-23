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

from collections.abc import Sequence

from .contracts import CoverageStatus

__all__ = ["render_coverage_and_gate_lines"]


def render_coverage_and_gate_lines(
    *,
    coverage: CoverageStatus,
    nothing_analyzed: bool,
    coverage_blocking: bool,
    missing_required: Sequence[str],
    exit_code: int,
    blocking_targets: Sequence[str],
    refused_unexpected: Sequence[str],
) -> list[str]:
    """The closing Coverage: and Gate: blocks. *refused_unexpected* names the
    unexpected targets the policy fails the gate for."""
    out: list[str] = ["Coverage:"]
    if coverage is CoverageStatus.COMPLETE:
        out.append("  Complete — every required target was analyzed.")
    elif nothing_analyzed:
        out.append("  Empty — no report was analyzed, so nothing was compared.")
    else:
        missing = ", ".join(missing_required) or "(none)"
        gated = "" if coverage_blocking else " (advisory)"
        out.append(f"  Incomplete — required target(s) unknown: {missing}.{gated}")

    out.append("Gate:")
    if exit_code == 0:
        # Deliberately does NOT claim "coverage complete": under
        # missing_required: warn a required gap is reported above but does
        # not fail the gate, so a passing result can still have an (advisory)
        # coverage gap.
        out.append(
            "  Passed — no gate-blocking findings under the configured policies."
        )
        return out
    parts = [f"exit {exit_code}"]
    if blocking_targets:
        parts.append(f"blocking: {', '.join(blocking_targets)}")
    if coverage_blocking:
        parts.append(
            "no comparison completed"
            if nothing_analyzed
            else "required coverage incomplete"
        )
    if refused_unexpected:
        parts.append(f"unexpected target(s) present: {', '.join(refused_unexpected)}")
    out.append("  Failed — " + "; ".join(parts) + ".")
    return out
