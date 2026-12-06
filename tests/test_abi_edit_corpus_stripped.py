"""The stripped ``{B,H}`` headers cell: the plan's primary configuration (B0).

Gating. Every operator the stripped configuration can observe runs here, under
each installed base producer (gcc and clang), with the header dump and no
DWARF on the library side. A cell must meet its expectation; a defect that
cannot be fixed in the same change is a strict xfail in ``abiforge/known.py``
with its ``docs/contribute/known-gaps.md`` row, exactly as in the PR and
matrix corpus tests. The cells run in the nightly tier only
(``edit_corpus_nightly``), never in the PR lane.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from abiforge.coverage import make_record, write_record
from abiforge.known import known_mismatch
from abiforge.model.config import Config, default_config
from abiforge.model.expect import issue_keys
from abiforge.model.seeds import Seed
from abiforge.operators import VERDICT_RANK, EditOp, matrix
from abiforge.run.harness import (
    COMPILERS,
    BaselineCache,
    debug_sections,
    label_toolchain,
    run_operator,
)
from abiforge.run.tiers import enabled_tiers, shard_spec
from abiforge.run.toolchains import (
    TOOLCHAIN_ENV,
    capability_gap,
    elf_link_unavailable,
    parse_selection,
)

pytestmark = [pytest.mark.integration, pytest.mark.edit_corpus_nightly]


#: The base producers the stripped cell is judged under.
PRODUCERS = ("gcc", "clang")


def _stripped(seed_lang: str, producer: str = "gcc") -> Config:
    return default_config(seed_lang, label_toolchain(producer)).with_(stripped=True)


def _selected_producers() -> tuple[str, ...]:
    """The producers ``ABICHECK_EDIT_CORPUS_TOOLCHAIN`` selects; all when unset."""
    wanted = {
        family for family, _ in parse_selection(os.environ.get(TOOLCHAIN_ENV, ""))
    }
    return tuple(p for p in PRODUCERS if not wanted or p in wanted)


def _version_mismatch(producer: str) -> str | None:
    """Why the plain-``PATH`` *producer* is not the selected major, if it is not."""
    versions = {
        v
        for family, v in parse_selection(os.environ.get(TOOLCHAIN_ENV, ""))
        if family == producer
    }
    if not versions or None in versions:
        return None
    have = label_toolchain(producer).version
    if have in versions:
        return None
    return f"{TOOLCHAIN_ENV} selects {producer} {sorted(versions)}, PATH has {have}"


def _write_report(cell_id: str, report: str) -> None:
    """Keep a failing cell's report for the scheduled workflow's artifact."""
    out = os.environ.get("ABICHECK_EDIT_CORPUS_REPORT_DIR")
    if out:
        safe = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in cell_id)
        Path(out).mkdir(parents=True, exist_ok=True)
        (Path(out) / f"stripped-{safe}.txt").write_text(report + "\n", encoding="utf-8")


def _cells() -> list[tuple[EditOp, Seed, str]]:
    cells: list[tuple[EditOp, Seed, str]] = []
    for producer in _selected_producers():
        for op, seed in matrix():
            if op.requires(_stripped(seed.lang, producer)) is None:
                cells.append((op, seed, producer))
    # The nightly workflow shards every corpus module the same way
    # (``ABICHECK_EDIT_CORPUS_SHARD=K/N``): each shard runs its stride.
    k, n = shard_spec()
    return cells[k - 1 :: n]


@pytest.fixture(scope="session")
def stripped_cache(tmp_path_factory: pytest.TempPathFactory) -> BaselineCache:
    return BaselineCache(tmp_path_factory.mktemp("stripped_old"))


@pytest.fixture(scope="session")
def stripped_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("stripped_new")


# Same gate as ``test_abi_edit_corpus_matrix.py``: the cells, and so the test, exist
# only when ``ABICHECK_EDIT_CORPUS_TIER`` names the nightly tier. Without it this
# module collects nothing, so no lane without the toolchain builds a cell.
if "nightly" in enabled_tiers():
    _CELLS = _cells()

    @pytest.mark.parametrize(
        "op,seed,producer",
        _CELLS,
        ids=[f"{op.name}@{seed.name}@{producer}" for op, seed, producer in _CELLS],
    )
    def test_stripped_headers_cell_meets_its_expectation(
        op: EditOp,
        seed: Seed,
        producer: str,
        stripped_cache: BaselineCache,
        stripped_root: Path,
    ) -> None:
        if shutil.which(COMPILERS[producer][1]) is None:
            pytest.skip(f"{producer} is not installed")
        mismatch = _version_mismatch(producer)
        if mismatch:
            pytest.skip(mismatch)
        cell_id = f"{op.name}@{seed.name}@{producer}"
        try:
            _check(op, seed, producer, stripped_cache, stripped_root)
        except Exception as exc:  # a pytest outcome is not an Exception
            _write_report(cell_id, f"{cell_id}: {type(exc).__name__}: {exc}")
            raise

    def _check(
        op: EditOp,
        seed: Seed,
        producer: str,
        stripped_cache: BaselineCache,
        stripped_root: Path,
    ) -> None:
        config = _stripped(seed.lang, producer)
        gap = elf_link_unavailable(seed, config) or capability_gap(op, config)
        if gap:
            pytest.skip(gap)
        outcome = run_operator(op, seed, config, stripped_cache, stripped_root)
        # The old side is built by the same harness: a leftover DWARF section there
        # would make the stripped claim false for every operator.
        assert debug_sections(stripped_cache.get(seed, config).so) == []
        assert outcome.verdict in VERDICT_RANK, outcome.verdict
        known = known_mismatch(op.name, seed.name, config)
        write_record(
            make_record(
                "nightly",
                op,
                seed.name,
                config,
                status="ran",
                cls="known-xfail"
                if known
                else ("mismatch" if outcome.failures else "agree"),
                verdict=outcome.verdict,
                produced=outcome.kinds,
                source="stripped",
            )
        )
        if known is not None:
            issues = issue_keys(outcome.failures)
            assert issues == known.issues and outcome.verdict in known.verdicts, (
                f"recorded mismatch {sorted(known.issues)} (verdict in "
                f"{sorted(known.verdicts)}) no longer reproduces: "
                f"verdict={outcome.verdict} kinds={sorted(outcome.kinds)} "
                f"issues={sorted(issues)}. If the detector was fixed, remove the "
                "abiforge/known.py entry and its known-gaps row."
            )
            pytest.xfail(known.reason)
        assert outcome.failures == (), (
            f"{op.name} on {seed.name} ({config.id}): verdict={outcome.verdict} "
            f"kinds={sorted(outcome.kinds)} problems={list(outcome.failures)} "
            f"(why: {op.why})"
        )
