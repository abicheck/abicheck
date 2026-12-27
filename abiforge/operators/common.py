"""Operators for the common library edits (``abiforge.model.common_edits``).

One :class:`EditOp` per step. ``COMMON_OPERATORS`` is every step;
``CORPUS_OPERATORS`` is the subset the corpus registry crosses with every
configuration axis (``common_edits.covering``). The full product runs over the
three evidence lanes in ``tests/test_abi_edit_corpus_common.py`` and on its own
through ``python -m abiforge.run.common_oracle``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from abiforge.model.common_debug_info import headerless_rules
from abiforge.model.common_edits import Seed, Step, covering, role_text
from abiforge.model.common_seeds import COMMON_SEEDS, STEPS, step_constructs
from abiforge.model.config import Config, StdRange, unmet
from abiforge.model.finding import ANY_ENTITY, EntityClaim, EntityRef
from abiforge.model.opkit import EditOp, Roles
from abiforge.model.seeds import RoleText
from abiforge.model.space import CONSTRUCT_BY_NAME

__all__ = ["COMMON_OPERATORS", "CORPUS_OPERATORS"]

_CXX20 = StdRange("c++", "c++20", "ISO/IEC 14882:2020")


def _no_native_gcc(config: Config) -> str | None:
    """Why no cell judges these edits under *config* (``EditOp.precondition``)."""
    if config.evidence == "headers" and config.header_backend == "gcc":
        return "the experimental native GCC backend records too few of these facts"
    return None


def _precondition(step: Step) -> Callable[[Config], str | None]:
    return lambda config: _no_native_gcc(config) or unmet(step.needs, config.flags)


def _operator(seed: Seed, step: Step) -> EditOp:
    new = role_text(step, step.new)

    def edit(_: Roles) -> dict[str, RoleText]:
        return {step.role: new}

    low, high = step.bounds
    groups = tuple(frozenset(g.split()) for g in step.kinds)
    kw: dict[str, Any] = {}
    forbidden: tuple[EntityClaim, ...] = ()
    if step.forbids:
        forbidden = (
            EntityClaim(
                EntityRef(ANY_ENTITY), False, frozenset(step.forbids), why=step.why
            ),
        )
    named: tuple[EntityClaim, ...] = ()
    if step.affects:
        named = (
            EntityClaim(
                EntityRef(step.prefix),
                True,
                groups[0],
                why=step.why,
                affects=step.affects.replace("$", step.prefix),
            ),
        )
    kw["claims"] = named + forbidden
    kw["rules"] = headerless_rules(step, forbidden)
    if step.since >= 202002:
        kw["standards"] = (_CXX20,)
    return EditOp(
        step.name,
        (step.role, seed.gate),
        edit,
        step.why,
        expected=frozenset().union(*(g for g in groups if len(g) == 1)),
        any_of=tuple(g for g in groups if len(g) > 1),
        verdict_min=low,
        verdict_max=high,
        touches=(step.role,),
        constructs=step_constructs(step),
        features=tuple(
            feature
            for name in step.constructs
            if (feature := CONSTRUCT_BY_NAME[name].feature)
        ),
        edit_classes=step.edit_classes,
        precondition=_precondition(step),
        host_arch=step.host_arch,
        **kw,
    )


COMMON_OPERATORS: tuple[EditOp, ...] = tuple(
    _operator(seed, step) for seed, step in STEPS.values()
)
_CORPUS = {step.name for seed in COMMON_SEEDS for step in covering(seed.steps)}
CORPUS_OPERATORS: tuple[EditOp, ...] = tuple(
    op for op in COMMON_OPERATORS if op.name in _CORPUS
)
