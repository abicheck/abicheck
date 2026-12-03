"""The ChangeKind taxonomy facts abiforge reads: what each kind means in the checker's catalog.

``model/`` and ``operators/`` import this module and nothing else from
``checkers/``: a kind's default verdict, its ``observable_at`` evidence
configurations, its binary-gated status and the finding vocabulary are
taxonomy facts, not judgements. The checker's verdicts go through the
``Checker`` protocol (``checkers/protocol.py``).
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass


@dataclass(frozen=True)
class ObservableSpec:
    """One ``Observability`` of a kind: its minimal evidence configurations.

    ``alternatives`` are frozensets of evidence atoms (``"B"``, ``"D"``, ``"H"``,
    ``"BD"``, ``"S"``, ``"G"``), an antichain. ``platform`` and ``language``
    restrict the spec to some values of those axes (``None`` = every value).
    """

    alternatives: frozenset[frozenset[str]]
    platform: frozenset[str] | None = None
    language: frozenset[str] | None = None
    arch: frozenset[str] | None = None


def default_verdict(kind_name: str) -> str | None:
    """The catalog's ``default_verdict`` of ``ChangeKind`` *kind_name*, or None."""
    from abicheck.model.change_catalog.assembled import REGISTRY
    from abicheck.model.change_catalog.kinds import ChangeKind

    meta = REGISTRY.get(ChangeKind[kind_name].value)
    return None if meta is None else meta.default_verdict.name


def binary_gated_kind_names() -> frozenset[str]:
    """The kinds ADR-084 caps to COMPATIBLE_WITH_RISK at binary or DWARF depth.

    The policy's own set (``BINARY_GATED``): a binary-producible kind whose
    API_BREAK verdict needs header or source evidence to be backed.
    """
    from abicheck.policy.binary_gated_contract import BINARY_GATED

    return frozenset(k.name for k in BINARY_GATED)


def observable_at(kind_name: str) -> tuple[ObservableSpec, ...] | None:
    """The ``observable_at`` of ``ChangeKind`` *kind_name*, or None when UNCLASSIFIED.

    None is a value, not an empty answer: the kind has no declared minimal
    configuration, so a cell cannot be built for it from its metadata.
    """
    from abicheck.model.change_catalog.assembled import REGISTRY
    from abicheck.model.change_catalog.kinds import ChangeKind

    meta = REGISTRY.get(ChangeKind[kind_name].value)
    if meta is None or not isinstance(meta.observable_at, tuple):
        return None
    return tuple(
        ObservableSpec(
            alternatives=frozenset(
                frozenset(str(s.value) for s in alt) for alt in obs.alternatives
            ),
            platform=(
                None
                if obs.condition is None or obs.condition.platform is None
                else frozenset(str(p.value) for p in obs.condition.platform)
            ),
            language=(
                None
                if obs.condition is None or obs.condition.language is None
                else frozenset(str(x.value) for x in obs.condition.language)
            ),
            arch=(
                None
                if obs.condition is None or obs.condition.arch is None
                else frozenset(str(a.value) for a in obs.condition.arch)
            ),
        )
        for obs in meta.observable_at
    )


def kind_names() -> tuple[str, ...]:
    """Every finding kind abicheck can report (``ChangeKind`` names)."""
    from abicheck.model.change_catalog.kinds import ChangeKind

    return tuple(k.name for k in ChangeKind)


def kind_catalog() -> Iterator[tuple[str, str, str]]:
    """(name, value, taxonomy module) for every ``ChangeKind``.

    The taxonomy module is the catalog file that declares the kind
    (``build``, ``platform``, ``symbols``, ``types``, ...), which the coverage
    report uses to place a kind in a scope bucket.
    """
    from abicheck.model.change_catalog import (
        build,
        disposition,
        platform,
        source,
        source_graph_risk,
        symbols,
        types,
    )
    from abicheck.model.change_catalog.kinds import ChangeKind

    modules = {
        "build": build.BUILD_ENTRIES,
        "disposition": disposition.DISPOSITION_ENTRIES,
        "platform": platform.PLATFORM_ENTRIES,
        "source": source.SOURCE_ENTRIES,
        "source_graph_risk": source_graph_risk.SOURCE_GRAPH_RISK_ENTRIES,
        "symbols": symbols.SYMBOLS_ENTRIES,
        "types": types.TYPES_ENTRIES,
    }
    module_of = {e.kind: mod for mod, entries in modules.items() for e in entries}
    for k in ChangeKind:
        yield k.name, k.value, module_of[k.value]
