# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""How far a rule's evidence reaches for a given toolchain (ADR-098 D8).

Compiler behaviour changes between versions, so a rule is only *witnessed*
for the versions abiforge actually ran it on. Inside the declared range but
outside the witnessed span it is *extrapolated*; anywhere else it does not
apply.
"""

from __future__ import annotations

from enum import StrEnum

from abicheck.model.knowledge.rules import Rule


class ToolchainScope(StrEnum):
    WITNESSED = "witnessed"
    EXTRAPOLATED = "extrapolated"
    OUT_OF_SCOPE = "out_of_scope"
    UNKNOWN = "unknown"  # the run did not establish its toolchain


def witnessed_span(
    rule: Rule, family: str
) -> tuple[tuple[int, ...], tuple[int, ...]] | None:
    versions = [w.version for w in rule.witnesses if w.family == family]
    return (min(versions), max(versions)) if versions else None


def _major_prefix(version: tuple[int, ...], bound: tuple[int, ...]) -> tuple[int, ...]:
    return version[: len(bound)]


def toolchain_scope(
    rule: Rule, family: str | None, version: tuple[int, ...] | None
) -> ToolchainScope:
    """Scope of *rule* for a run built by *family* *version*.

    A rule that declares no compiler condition is toolchain-independent: it
    is witnessed whatever compiler ran, because abiforge declared no axis on
    which its behaviour varies.
    """
    if not rule.compilers:
        return ToolchainScope.WITNESSED
    if family is None:
        return ToolchainScope.UNKNOWN
    declared = [c for c in rule.compilers if c.family == family]
    if not declared:
        return ToolchainScope.OUT_OF_SCOPE  # the family alone decides this
    if version is None:
        return ToolchainScope.UNKNOWN
    in_declared = any(
        (
            c.min_version is None
            or _major_prefix(version, c.min_version) >= c.min_version
        )
        and (
            c.max_version is None
            or _major_prefix(version, c.max_version) <= c.max_version
        )
        for c in declared
    )
    if not in_declared:
        return ToolchainScope.OUT_OF_SCOPE
    span = witnessed_span(rule, family)
    if span is not None and span[0] <= version <= span[1]:
        return ToolchainScope.WITNESSED
    return ToolchainScope.EXTRAPOLATED
