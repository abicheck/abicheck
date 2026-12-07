# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""The policy input export accounting needs, for callers in layers that
may import policy: the exports the contract
admits as template instantiations (or their class artifacts), each mapped to
the template it instantiates -- so accounting never calls an admitted export
"undocumented"."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..model.snapshot import AbiSnapshot


def admitted_template_map(snapshot: AbiSnapshot) -> dict[str, str]:
    """Each admitted export with its public template; empty without
    header provenance."""
    from .public_surface_closure import resolve_public_surface
    from .public_template_instantiations import admitted_template_exports

    return admitted_template_exports(snapshot, resolve_public_surface(snapshot))
