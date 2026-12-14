"""The generation ledger derives today's generation numbers and reaches every step.

ADR-062 D2 splits the stored version axes. The ledger is the one place a
generation step is declared; the heads (``EXTRACTOR_GENERATION`` and friends)
are derived from it. These tests pin that the derived values equal the numbers
that were hand-bumped before the split, so a refactor cannot silently change a
stamp that is written into every package, and that every declared step is
actually reachable through the accessors the rest of the code uses.
"""

from __future__ import annotations

import pytest

from abicheck.storage import (
    generation_ledger as ledger,
    reader_compatibility,
    storage_versions,
)
from abicheck.storage.generation_ledger import (
    EXTRACTOR_GENERATION,
    LEDGER,
    RESOLVER_GENERATION,
    SOURCE_GENERATION,
    UNSTATED_GENERATION,
    GenerationAxis,
    GenerationStep,
    spelling_change_at,
    spelling_steps_between,
    steps_on_axis,
    this_build_generations,
)
from abicheck.storage.generation_spelling_types import is_placeholder_reason

# (axis, the value the hand-bumped literal held before the ledger, the head
# accessor). These are the numbers stamped into packages today.
_TODAY_HEADS = [
    pytest.param(GenerationAxis.EXTRACTOR, 150, EXTRACTOR_GENERATION, id="extractor"),
    pytest.param(GenerationAxis.RESOLVER, 10, RESOLVER_GENERATION, id="resolver"),
    pytest.param(GenerationAxis.SOURCE, 26, SOURCE_GENERATION, id="source"),
]


@pytest.mark.parametrize(("axis", "today", "head"), _TODAY_HEADS)
def test_derived_head_equals_today_value(
    axis: GenerationAxis, today: int, head: int
) -> None:
    assert head == today
    assert steps_on_axis(axis)[-1].generation == today


@pytest.mark.parametrize(
    ("name", "value", "expected"),
    [
        pytest.param(
            "PACKAGE_FORMAT_VERSION",
            storage_versions.PACKAGE_FORMAT_VERSION,
            2,
            id="package-format",
        ),
        pytest.param(
            "COMPARISON_CONTRACT_VERSION",
            storage_versions.COMPARISON_CONTRACT_VERSION,
            1,
            id="comparison-contract",
        ),
        pytest.param(
            "UNSTATED_VERSION",
            storage_versions.UNSTATED_VERSION,
            0,
            id="unstated-version",
        ),
        pytest.param(
            "UNSTATED_GENERATION", UNSTATED_GENERATION, 0, id="unstated-generation"
        ),
    ],
)
def test_fixed_axis_constants_are_unchanged(
    name: str, value: int, expected: int
) -> None:
    assert value == expected, name


def test_this_build_generations_matches_today() -> None:
    assert this_build_generations() == (150, 10, UNSTATED_GENERATION)
    assert this_build_generations(carries_source_facts=True) == (150, 10, 26)


def test_extractor_steps_are_contiguous_from_one() -> None:
    # Only the extractor axis carries a per-generation history; resolver and
    # source carry their current head (see generation_ledger).
    generations = [step.generation for step in steps_on_axis(GenerationAxis.EXTRACTOR)]
    assert generations == list(range(1, len(generations) + 1))


@pytest.mark.parametrize(
    ("axis", "head"),
    [
        pytest.param(GenerationAxis.RESOLVER, 10, id="resolver-head-only"),
        pytest.param(GenerationAxis.SOURCE, 26, id="source-head-only"),
    ],
)
def test_resolver_and_source_declare_their_head_step(
    axis: GenerationAxis, head: int
) -> None:
    assert [step.generation for step in steps_on_axis(axis)] == [head]


def test_no_duplicate_axis_generation_pairs() -> None:
    pairs = [(step.axis, step.generation) for step in LEDGER]
    assert len(pairs) == len(set(pairs))


@pytest.mark.parametrize(
    "step",
    [pytest.param(step, id=f"{step.axis.value}-{step.generation}") for step in LEDGER],
)
def test_every_declared_step_is_reachable(step: GenerationStep) -> None:
    # Reachable through the axis accessor the head is derived from.
    assert step in steps_on_axis(step.axis)
    if step.axis is GenerationAxis.EXTRACTOR:
        # And through the rewrite lookup the migrations use, returning the very
        # row the step declared.
        assert spelling_change_at(step.generation) is step.spelling
        assert step in spelling_steps_between(0, EXTRACTOR_GENERATION)


@pytest.mark.parametrize(
    "step",
    [
        pytest.param(step, id=f"extractor-{step.generation}")
        for step in LEDGER
        if step.axis is GenerationAxis.EXTRACTOR
    ],
)
def test_every_extractor_step_declares_a_real_reason(step: GenerationStep) -> None:
    assert step.spelling is not None
    assert not is_placeholder_reason(step.reason), step.generation


@pytest.mark.parametrize(
    ("generation", "rewrites"),
    [
        pytest.param(6, (("AutoType", "auto"),), id="castxml-autotype"),
        pytest.param(1, (), id="baseline-generation"),
    ],
)
def test_rewrites_are_looked_up_through_the_ledger(
    generation: int, rewrites: tuple[tuple[str, str], ...]
) -> None:
    change = spelling_change_at(generation)
    assert change is not None
    assert change.rewrites == rewrites


def test_spelling_lookup_outside_the_ledger_is_none() -> None:
    assert spelling_change_at(EXTRACTOR_GENERATION + 1) is None
    assert spelling_change_at(0) is None


@pytest.mark.parametrize(
    ("low", "high", "empty"),
    [
        pytest.param(5, 5, True, id="equal-bounds"),
        pytest.param(9, 3, True, id="reversed-bounds"),
        pytest.param(0, 1, False, id="first-generation"),
    ],
)
def test_spelling_steps_between_is_half_open(low: int, high: int, empty: bool) -> None:
    steps = spelling_steps_between(low, high)
    assert (not steps) is empty
    assert all(low < step.generation <= high for step in steps)


def test_generation_step_rejects_generation_below_one() -> None:
    with pytest.raises(ValueError, match="numbered from 1"):
        GenerationStep(GenerationAxis.EXTRACTOR, 0, "never a real step")


def test_axis_values_are_the_stored_axis_names() -> None:
    assert [axis.value for axis in GenerationAxis] == [
        "extractor",
        "resolver",
        "source",
    ]


def test_reader_compatibility_uses_the_same_heads() -> None:
    # The reader must compare against the same numbers the clock stamps.
    assert (
        reader_compatibility.check_reader_compatibility(
            storage_versions.StorageVersions(
                package_format_version=2,
                comparison_contract_version=1,
                extractor_generation=ledger.EXTRACTOR_GENERATION,
                resolver_generation=ledger.RESOLVER_GENERATION,
                source_generation=ledger.SOURCE_GENERATION,
            ),
            reader_extractor_generation=EXTRACTOR_GENERATION,
            reader_resolver_generation=RESOLVER_GENERATION,
            reader_source_generation=SOURCE_GENERATION,
        ).semantics_differ
        is False
    )
