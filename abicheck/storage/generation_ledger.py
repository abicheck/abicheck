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

"""The generation clock: every generation step is declared once, here (ADR-062 D2).

A :class:`GenerationStep` names one bump of one generation axis: its axis, its
generation number, the reason the bump was made and, for an extractor step
that changed how a stored type is spelled, the rewrite row that lets an older
document be read under the new spelling. The head of each axis
(:data:`EXTRACTOR_GENERATION`, :data:`RESOLVER_GENERATION`,
:data:`SOURCE_GENERATION`) is derived from those steps rather than typed in
beside them, so a bump is one new declaration and cannot drift away from its
reason or its migration row.

The extractor axis is declared by the audited rows in
``generation_spelling_rows`` (one per generation, 1 through the head). The
resolver and source axes carry only their current head: the per-step history
of those two axes was never recorded in code, so it is not invented here.

Readers and migrations look up rewrites through :func:`spelling_change_at`
and :func:`spelling_steps_between`, never through the row table directly.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from .generation_spelling_rows import SPELLING_MIGRATIONS
from .generation_spelling_types import GenerationSpellingChange

__all__ = [
    "EXTRACTOR_GENERATION",
    "FactGenerations",
    "GenerationAxis",
    "GenerationStep",
    "LEDGER",
    "RESOLVER_GENERATION",
    "SOURCE_GENERATION",
    "UNSTATED_GENERATION",
    "spelling_change_at",
    "spelling_steps_between",
    "steps_on_axis",
    "this_build_generations",
]


class GenerationAxis(StrEnum):
    """The three independent generation axes a stored package carries."""

    EXTRACTOR = "extractor"
    RESOLVER = "resolver"
    SOURCE = "source"


#: A generation the package did not record (a legacy writer): unknown, never
#: drift.
UNSTATED_GENERATION = 0

#: ``(extractor_generation, resolver_generation, source_generation)`` of the
#: build that produced a package's facts.
FactGenerations = tuple[int, int, int]


@dataclass(frozen=True)
class GenerationStep:
    """One declared bump of one generation axis.

    *reason* says what changed for the same input. *spelling* is the rewrite
    row the step declared, or ``None`` when the step has no row (the
    resolver and source axes carry no rows).
    """

    axis: GenerationAxis
    generation: int
    reason: str
    spelling: GenerationSpellingChange | None = None

    def __post_init__(self) -> None:
        if self.generation < 1:
            raise ValueError(
                f"a generation step is numbered from 1; got {self.generation} "
                f"on the {self.axis} axis"
            )


_RESOLVER_HEAD = GenerationStep(
    GenerationAxis.RESOLVER,
    6,
    "resolution semantics: provider selection, alias normalization, "
    "symbol-version handling, reachability (per-step history not yet in the "
    "ledger; current head only)",
)

_SOURCE_HEAD = GenerationStep(
    GenerationAxis.SOURCE,
    20,
    "L4 normalizes unused structured-binding attributes and resolves pack sizes in "
    "control scopes and lambdas with explicit or default captures. Clang marks implicit functions.",
)

#: Every declared generation step, all axes. Extractor steps come from the
#: audited rows; each carries the row it declared.
LEDGER: tuple[GenerationStep, ...] = (
    *(
        GenerationStep(GenerationAxis.EXTRACTOR, generation, change.reason, change)
        for generation, change in sorted(SPELLING_MIGRATIONS.items())
    ),
    _RESOLVER_HEAD,
    _SOURCE_HEAD,
)


def steps_on_axis(axis: GenerationAxis) -> tuple[GenerationStep, ...]:
    """Every declared step on *axis*, in generation order."""
    return tuple(
        sorted(
            (step for step in LEDGER if step.axis is axis),
            key=lambda step: step.generation,
        )
    )


def _head(axis: GenerationAxis) -> int:
    return steps_on_axis(axis)[-1].generation


#: Extractor semantics generation (ADR-062 D2). Stamped into every package this
#: build writes. Bump it by declaring a new extractor step in the ledger.
EXTRACTOR_GENERATION = _head(GenerationAxis.EXTRACTOR)

#: Resolution semantics generation (ADR-062 D2): provider selection, alias
#: normalization, symbol-version handling, reachability. Bump it when a graph
#: derived from the same stored facts would change.
RESOLVER_GENERATION = _head(GenerationAxis.RESOLVER)

#: Source-tier semantics generation (ADR-062 D2 amendment): what the L4 source
#: extractors and the L5 graph passes record for the same build tree. Stamped
#: only on a package that carries source-tier facts.
SOURCE_GENERATION = _head(GenerationAxis.SOURCE)


def spelling_change_at(generation: int) -> GenerationSpellingChange | None:
    """The rewrite row the extractor step at *generation* declared, if any."""
    for step in steps_on_axis(GenerationAxis.EXTRACTOR):
        if step.generation == generation:
            return step.spelling
    return None


def spelling_steps_between(low: int, high: int) -> Sequence[GenerationStep]:
    """Extractor steps with a rewrite row, introduced after *low* and at or
    before *high*, in generation order. Empty when *high* is not after *low*."""
    return tuple(
        step
        for step in steps_on_axis(GenerationAxis.EXTRACTOR)
        if step.spelling is not None and low < step.generation <= high
    )


def this_build_generations(*, carries_source_facts: bool = False) -> FactGenerations:
    """The triple for facts this build extracts itself (read at call time).

    The source axis is stamped only when the package carries source-tier (L4/L5)
    facts. A package of binary-and-header facts alone leaves it unstated, so a
    change to the source extractors cannot drift an L2 snapshot (ADR-062 D2).
    """
    source = SOURCE_GENERATION if carries_source_facts else UNSTATED_GENERATION
    return EXTRACTOR_GENERATION, RESOLVER_GENERATION, source
