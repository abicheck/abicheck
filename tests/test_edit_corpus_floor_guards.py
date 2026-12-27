"""The nightly draw meets its own coverage floor on every seed.

The nightly tier's seed is the day of the year, its floor is one fixed list of
kinds. A floor kind the day's draw left out turned the scheduled run red with
nothing wrong in abicheck. The oracle is each edit's own expectation, read off
the cells the tier really generates.
"""

from __future__ import annotations

import sys
from collections import Counter

import pytest

from abiforge.model.config import Toolchain
from abiforge.model.expect import Expectation
from abiforge.operators import OP_BY_NAME, matrix
from abiforge.run import floor_guards as guards, tiers, toolchains as tcs
from tests._linux_host import linux_host as linux_host

pytestmark = pytest.mark.usefixtures("linux_host")

GCC13, GCC14 = (
    Toolchain("gcc", 13, "gcc-13", "g++-13"),
    Toolchain("gcc", 14, "gcc-14", "g++-14"),
)
CLANG18, CLANG19 = (
    Toolchain("clang", 18, "clang-18", "clang++-18"),
    Toolchain("clang", 19, "clang-19", "clang++-19"),
)


@pytest.fixture(autouse=True)
def _nightly_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """The nightly tier runs on Linux; its cells follow the host's object format."""
    monkeypatch.setattr(sys, "platform", "linux")


def _shown(cell: tiers.Cell) -> set[str]:
    """The kinds the cell's ground truth names, without the module's helper."""
    if cell.op.requires(cell.config) is not None:
        return set()
    exp: Expectation = cell.op.expect(cell.config)
    if not exp.observable:
        return set()
    return set(exp.expected) | {k for group in exp.any_of for k in group}


@pytest.mark.parametrize("seed", [200, 356])  # each left a floor kind undrawn
def test_every_floor_kind_has_a_cell_on_every_day(
    monkeypatch: pytest.MonkeyPatch, seed: int
) -> None:
    monkeypatch.setattr(tcs, "discover", lambda: (GCC13, GCC14, CLANG18, CLANG19))
    monkeypatch.setattr(tiers, "std_flag", lambda tc, std: f"-std={std.name}")
    monkeypatch.setattr(tiers, "_m32_buildable", lambda *a, **k: True)
    for var in (
        tcs.TOOLCHAIN_ENV,
        tcs.CONSUMER_TOOLCHAIN_ENV,
        "ABICHECK_EDIT_CORPUS_SHARD",
    ):
        monkeypatch.delenv(var, raising=False)
    count: Counter[str] = Counter()
    for cell in tiers.nightly_cells(seed):
        count.update(_shown(cell))
    assert not {k for k in guards.nightly_floor() if count[k] < 1}
    # Shown by a source-replay configuration only, which is no axis of the draw.
    assert count["CALL_GRAPH_PUBLIC_ENTRY_REACHABILITY_CHANGED"] >= 1


def _guards(floor: set[str], drawn: list[tuple[object, object]] | None = None):
    return guards.floor_guards(
        drawn or [],  # type: ignore[arg-type]
        matrix(),
        [CLANG19, GCC14],
        lambda lang, tc: tiers.stds(lang),
        frozenset(floor),
    )


@pytest.mark.parametrize(
    "kind",
    [
        "CALL_GRAPH_PUBLIC_ENTRY_REACHABILITY_CHANGED",
        "TOOLCHAIN_FLAG_DRIFT",
        "VAR_ADDED_ELF_ONLY",
        "FUNC_REMOVED",
    ],
)
def test_an_undrawn_kind_gets_a_plain_cell_that_shows_it(kind: str) -> None:
    out = _guards({kind})
    assert 1 <= len(out) <= 2
    for op, seed, config in out:
        assert op.applies_to(seed)
        assert kind in _shown(tiers.Cell(op, seed, config))
        assert config.flags.bits == 64  # needs no multilib


def test_a_kind_drawn_often_enough_gets_no_guard() -> None:
    op, _, config = _guards({"FUNC_REMOVED"})[0]
    assert _guards({"FUNC_REMOVED"}, [(op, config)] * guards.MIN_DRAWN) == []
    assert _guards({"FUNC_REMOVED"}, [(op, config)] * (guards.MIN_DRAWN - 1))


def test_a_kind_no_edit_shows_gets_no_cell() -> None:
    # The floor check, not the generator, reports a kind nothing can show.
    assert _guards({"NOT_A_KIND"}) == []
    assert "src_public_entry_calls_internal" in OP_BY_NAME
