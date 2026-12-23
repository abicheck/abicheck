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

"""Scope the changes to debug types no supplied header declares.

``compare/undeclared_debug_types.py`` records them whatever contract is
selected. Under the public-header scope such a type is reachable from no
public API root, because no header the caller supplied names it, so its finding
goes to the out-of-surface ledger with that reason.

This is its own step, ahead of ``FilterNonPublicSurface``, because that step
keeps a type name it cannot find in the header model and keeps everything when
the header surface did not resolve. Both are right for a finding whose origin
is unknown; this one states that no header declares its type.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...compare.undeclared_debug_types import is_undeclared_debug_type_finding
from ...post_processing import _change_matches_symbols
from ...surface import REASON_NON_PUBLIC_TYPE

if TYPE_CHECKING:
    from ...model.change import Change
    from .run_state import PipelineContext


class ScopeUndeclaredDebugTypes:
    """Move undeclared debug types' findings out of the public surface."""

    name = "scope_undeclared_debug_types"

    def run(self, changes: list[Change], ctx: PipelineContext) -> list[Change]:
        if not ctx.scope_to_public_surface:
            return changes
        # ``--public-symbol`` commits to a name whatever the headers say.
        committed = ctx.force_public_symbols
        kept: list[Change] = []
        for change in changes:
            if not is_undeclared_debug_type_finding(change) or (
                committed and _change_matches_symbols(change, committed)
            ):
                kept.append(change)
                continue
            change.surface_exclusion_reason = REASON_NON_PUBLIC_TYPE
            ctx.out_of_surface.append(change)
        return kept
