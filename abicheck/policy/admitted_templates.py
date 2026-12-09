# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""The policy input export accounting needs, for callers in layers that
may import policy: the exports the contract
admits as template instantiations (or their class artifacts), each mapped to
the template it instantiates -- so accounting never calls an admitted export
"undocumented"."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

from ..model.execution_cache import request_key
from ..model.execution_cache_scoped import ScopedCache

if TYPE_CHECKING:
    from ..model.snapshot import AbiSnapshot

_TEMPLATES = ScopedCache("abicheck.policy.admitted_templates")


@contextmanager
def admitted_template_scope() -> Iterator[None]:
    """Share the admitted export map for the lifetime of export accounting."""
    with _TEMPLATES.scope():
        yield


def admitted_template_map(snapshot: AbiSnapshot) -> dict[str, str]:
    """Each admitted export with its public template; empty without
    header provenance."""
    from .public_surface_closure import resolve_admitted_template_exports

    return _TEMPLATES.get_or_compute(
        request_key(name="admitted_template_map", subject=id(snapshot)),
        lambda: resolve_admitted_template_exports(snapshot),
        pin=snapshot,
    )
