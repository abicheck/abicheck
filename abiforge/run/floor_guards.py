"""Cells the nightly draw owes its own coverage floor.

The nightly tier draws its configurations from a seed that changes every day
and is then held to one fixed floor: the kinds in the ledger's
``verified_floor["nightly"]``. The draw covers every *pair* of axis values, not
every kind, so a kind an edit shows under few configurations is drawn once or
twice on some days and never on others, and a kind only an L3-L5 configuration
shows (``Config.sources`` is not an axis) is never drawn at all.

``floor_guards`` closes that gap: every floor kind the draw expects in fewer
than ``MIN_DRAWN`` cells also gets one plain cell per producer family that can
show it. The answer depends on the ledger and the drawn cells only.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from pathlib import Path

from abiforge.model.config import Config, Standard, Toolchain, default_config
from abiforge.model.opkit import EditOp
from abiforge.model.seeds import Seed

__all__ = ["MIN_DRAWN", "expected_kinds", "floor_guards", "nightly_floor"]

#: Below this many drawn cells a kind is one unbuildable flag combination away
#: from an unverified floor.
MIN_DRAWN = 3

_LEDGER = Path(__file__).parents[1] / "coverage_ledger.json"

#: The evidence a guard tries, weakest input first; the first one the edit's own
#: expectation says shows the kind is used.
_VARIANTS: tuple[dict[str, object], ...] = (
    {},
    {"evidence": "dwarf"},
    {"evidence": "binary"},
    {"evidence": "headers", "stripped": True},
    {"build_data": True},
    {"sources": True, "header_backend": "clang"},
)


def nightly_floor() -> frozenset[str]:
    ledger = json.loads(_LEDGER.read_text(encoding="utf-8"))
    return frozenset(ledger["verified_floor"]["nightly"])


def expected_kinds(op: EditOp, config: Config) -> frozenset[str]:
    """Every kind *op* must or may show at *config*; empty when it cannot run."""
    if op.requires(config) is not None:
        return frozenset()
    exp = op.expect(config)
    return exp.expected.union(*exp.any_of) if exp.observable else frozenset()


def _plain_configs(
    op: EditOp, lang: str, tc: Toolchain, standards: Sequence[Standard]
) -> Iterator[Config]:
    base = default_config(lang, tc)
    usable = [s for s in standards if op.standard_ok(s)]
    std = base.std if base.std in usable else next(reversed(usable), None)
    if std is not None:
        for changes in _VARIANTS:
            yield base.with_(std=std, **changes)


def floor_guards(
    drawn: Iterable[tuple[EditOp, Config]],
    matrix: Sequence[tuple[EditOp, Seed]],
    producers: Sequence[Toolchain],
    standards: Callable[[str, Toolchain], Sequence[Standard]],
    floor: frozenset[str] | None = None,
) -> list[tuple[EditOp, Seed, Config]]:
    """One plain cell per producer and under-drawn floor kind.

    *standards* lists what a producer accepts in a language, oldest first.
    """
    count: Counter[str] = Counter()
    for op, config in drawn:
        count.update(expected_kinds(op, config))
    wanted = nightly_floor() if floor is None else floor
    out: list[tuple[EditOp, Seed, Config]] = []
    for tc in producers:
        open_kinds = {k for k in wanted if count[k] < MIN_DRAWN}
        for op, seed in matrix:
            if not open_kinds:
                break
            for config in _plain_configs(op, seed.lang, tc, standards(seed.lang, tc)):
                shown = expected_kinds(op, config) & open_kinds
                if shown:
                    out.append((op, seed, config))
                    open_kinds -= shown
    return out
