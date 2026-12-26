# SPDX-License-Identifier: Apache-2.0
"""The template graph's answer for a record named without its defaults.

Clang's record is ``Box<int>`` when the trailing arguments are the template's
defaults, and the node of the template graph is ``Box<int,Alloc<int>>``. The
first is a proper prefix of the second, and of every other specialization that
starts with ``int``. So it reads an origin only from the nodes that no other
record is, and only when those agree.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from ..model.specialization_spelling import split_top_level
from .uninstantiated_records import (
    specialization_spelling,
    spelling_key,
    template_of,
)

if TYPE_CHECKING:
    from ..model import AbiSnapshot

__all__ = ["shortened_origins"]


def shortened_origins(
    snapshot: AbiSnapshot, origins: Mapping[str, tuple[str, str]]
) -> dict[str, tuple[str, str]]:
    """The *origins* of the records that leave defaulted arguments out."""
    graph = getattr(snapshot, "surface_graph", None)
    if graph is None:
        return {}
    records = {specialization_spelling(t) for t in snapshot.declarations.types}
    found: dict[str, set[tuple[str, str] | None]] = {}
    for node in graph.nodes:
        if node.kind != "template_instantiation":
            continue
        full = spelling_key(node.label)
        template = template_of(full)
        if template is None or full in records:
            continue
        arguments = split_top_level(full[len(template) + 1 : -1], ",")
        for count in range(len(arguments)):
            short = f"{template}<{','.join(arguments[:count])}>"
            if short in records:
                # A specialization with its own body has no origin.
                found.setdefault(short, set()).add(origins.get(full))
    return {
        short: origin
        for short, answers in found.items()
        if len(answers) == 1 and (origin := next(iter(answers))) is not None
    }
