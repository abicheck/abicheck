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

"""Surface-metric drift detection (ADR-027 A1 / D1.2).

Computes the same single-snapshot metrics as ``surface-report`` for the old and
new snapshots and surfaces the *aggregate deltas* as informational
``COMPATIBLE`` findings. These never drive a breaking verdict on their own — the
individual additions/removals are already reported per-symbol; this is the net
roll-up signal, emitted only with ``--surface-metrics``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .diff_helpers import make_change
from .model import AbiSnapshot
from .model.change import Change
from .model.change_catalog.kinds import ChangeKind
from .model.type_evidence import side_has_type_evidence
from .model.undefined_records import undefined_records
from .surface_graph import (
    SurfaceMetrics,
    compute_surface_metrics,
    unresolved_export_ratio,
)

if TYPE_CHECKING:
    from .model.identity import EntityId

# Minimum rise in the undocumented-export fraction (in absolute ratio points)
# before it is reported, so floating-point noise / a single symbol on a tiny
# surface does not trip the signal.
_RATIO_EPSILON = 0.01


def _public_decl_count(m: SurfaceMetrics) -> int:
    return m.public_functions + m.public_variables + m.public_types + m.public_enums


def _count_alike(old: AbiSnapshot, new: AbiSnapshot) -> bool:
    """Whether both sides describe their types equally far: one that names none,
    or leaves other records undefined, counts fewer of the same library."""
    return side_has_type_evidence(old) == side_has_type_evidence(
        new
    ) and undefined_records(old) == undefined_records(new)


def diff_surface_metrics(
    old: AbiSnapshot,
    new: AbiSnapshot,
    *,
    old_public_entity_ids: frozenset[EntityId] | None = None,
    new_public_entity_ids: frozenset[EntityId] | None = None,
    old_public_type_names: frozenset[str] | None = None,
    new_public_type_names: frozenset[str] | None = None,
    public_surfaces: object | None = None,
) -> list[Change]:
    """Return informational metric-drift findings between *old* and *new*.

    Deterministic and side-effect free. All emitted findings are COMPATIBLE.

    *old_public_entity_ids*/*new_public_entity_ids* (ADR-063 Phase 3 D5):
    each side's own already-resolved public-surface id set, threaded to
    its *matching* ``compute_surface_metrics()`` call below — see
    ``pattern_verdicts.apply_pattern_verdicts``'s identical parameter pair
    for why old/new must never share one set. ``None`` (every call site
    outside ``compare()``'s own pipeline) preserves the exact pre-Phase-3
    ``Visibility.PUBLIC``-derived behavior on that side.

    *old_public_type_names*/*new_public_type_names*: each side's resolved
    public type closure (``PublicSurfaceQuery.public_type_names``), passed
    through to ``compute_surface_metrics``; resolving it is policy's job, not
    this compare-layer module's.

    *public_surfaces*: the comparison's shared resolutions (policy's
    ``ComparisonPublicSurfaces``, opaque to this layer), read by the
    ``unresolved_export_ratio_increased`` check instead of resolving again.
    """
    om = compute_surface_metrics(
        old,
        public_entity_ids=old_public_entity_ids,
        public_type_names=old_public_type_names,
    )
    nm = compute_surface_metrics(
        new,
        public_entity_ids=new_public_entity_ids,
        public_type_names=new_public_type_names,
    )
    changes: list[Change] = []

    old_count = _public_decl_count(om)
    new_count = _public_decl_count(nm)
    if not _count_alike(old, new):
        new_count = old_count
    if new_count > old_count:
        changes.append(
            make_change(
                ChangeKind.PUBLIC_SURFACE_GREW,
                symbol="<surface>",
                detail=str(new_count - old_count),
                old=str(old_count),
                new=str(new_count),
            )
        )
    elif new_count < old_count:
        changes.append(
            make_change(
                ChangeKind.PUBLIC_SURFACE_SHRANK,
                symbol="<surface>",
                detail=str(new_count - old_count),
                old=str(old_count),
                new=str(new_count),
            )
        )

    if nm.undocumented_export_ratio - om.undocumented_export_ratio > _RATIO_EPSILON:
        changes.append(
            make_change(
                ChangeKind.UNDOCUMENTED_EXPORT_RATIO_INCREASED,
                symbol="<surface>",
                old=f"{om.undocumented_export_ratio:.1%}",
                new=f"{nm.undocumented_export_ratio:.1%}",
                old_value=f"{om.undocumented_export_ratio:.4f}",
                new_value=f"{nm.undocumented_export_ratio:.4f}",
            )
        )

    changes.extend(_unresolved_export_ratio_drift(old, new, public_surfaces))
    return changes


def _unresolved_export_ratio_drift(
    old: AbiSnapshot,
    new: AbiSnapshot,
    surfaces: object | None,
) -> list[Change]:
    """``unresolved_export_ratio_increased`` when the share of exports the
    parsed public headers do not let the contract place rose by more than
    ``_RATIO_EPSILON`` (``buildsource.export_resolution``; nothing when
    either side has no export table or no header provenance)."""
    o = unresolved_export_ratio(old, surfaces)
    n = unresolved_export_ratio(new, surfaces) if o is not None else None
    if o is None or n is None or n - o <= _RATIO_EPSILON:
        return []
    return [
        make_change(
            ChangeKind.UNRESOLVED_EXPORT_RATIO_INCREASED,
            symbol="<surface>",
            old=f"{o:.1%}",
            new=f"{n:.1%}",
            old_value=f"{o:.4f}",
            new_value=f"{n:.4f}",
        )
    ]
