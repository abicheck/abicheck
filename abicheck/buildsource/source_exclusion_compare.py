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

"""Comparing two source surfaces that ``sources.exclude`` narrowed differently.

A baseline dumped before a ``sources.exclude`` rule was added holds entities the
new side no longer looks for. Reading their absence as a removal would report
breaks nobody made, so removals are withheld for that pair and the withholding
is itself a finding. Under the same rules on both sides nothing changes.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping
from typing import Any

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from .fact_set import FactCompatibility
from .source_abi import EVIDENCE_TIER_L4, SourceAbiSurface

#: Key of the recorded narrowing in ``SourceAbiSurface.coverage``:
#: ``{"patterns": [...], "units": {source: pattern}}``.
COVERAGE_KEY = "source_exclusion"

#: How many units the finding names.
_NAMED_UNITS = 10


def _recorded(surface: SourceAbiSurface) -> tuple[frozenset[str], Mapping[str, str]]:
    coverage = surface.coverage if isinstance(surface.coverage, dict) else {}
    raw = coverage.get(COVERAGE_KEY)
    raw = raw if isinstance(raw, dict) else {}
    units = raw.get("units")
    patterns: Iterable[Any] = raw.get("patterns") or ()
    return (
        frozenset(str(p) for p in patterns),
        units if isinstance(units, dict) else {},
    )


def newly_excluded_units(old: SourceAbiSurface, new: SourceAbiSurface) -> list[str]:
    """Units the new side dropped by a rule the old side did not have.

    For those, an entity missing from the new surface may only be one nobody
    looked for. Under the same rules on both sides nothing is newly excluded,
    and the old side's own extra rules can only hide additions.
    """
    old_patterns, _ = _recorded(old)
    _, new_units = _recorded(new)
    return sorted(u for u, p in new_units.items() if p not in old_patterns)


def withhold_newly_excluded(
    old: SourceAbiSurface, new: SourceAbiSurface, compat: FactCompatibility
) -> tuple[FactCompatibility, list[Change]]:
    """*compat* with removals withheld where the new side looked at less."""
    units = newly_excluded_units(old, new)
    if not units:
        return compat, []
    more = len(units) - _NAMED_UNITS
    named = ", ".join(units[:_NAMED_UNITS]) + (f" and {more} more" if more > 0 else "")
    change = Change(
        kind=ChangeKind.SOURCE_FACT_COVERAGE_INCOMPLETE,
        symbol="",
        description=(
            f"sources.exclude dropped {len(units)} compile unit(s) on the new side "
            f"by a rule the old side was not collected under: {named}. A "
            "declaration, macro, template or inline body missing from the new "
            "source surface may only be one no longer looked at, so source-level "
            "removals are withheld for this pair; the binary and header "
            "comparisons are not affected. Collect both sides with the same "
            "sources.exclude for a full source comparison."
        ),
        old_value="",
        new_value=named,
        source_location=f"[{EVIDENCE_TIER_L4}]",
    )
    return dataclasses.replace(compat, structured_facts_comparable=False), [change]
