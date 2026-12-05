"""Trace conformance: does the real dedup -> verdict -> exit pipeline obey
formal/tla/ChangeKindDecision.tla?

The model's transition relation is transcribed in
``formal/tla/check_changekind_decision.py``; its fold edges and "same fact"
relation are read from the code (``catalog_edges``/``catalog_twins``). Here the
REAL pipeline runs (``DispositionPipeline([DeduplicateCrossDetector()])``, the
disposition ledger, ``compute_verdict``, ``legacy_exit_code``) on generated
``Change`` lists, and each observed step is checked against the model, as
``formal/tla/check_trace.py`` does for DispositionTrace.tla:

* every input finding is kept, or recorded ``DEDUPLICATED`` and folded along a
  model edge into a kept survivor (``Dedup(f, g)``; NoSilentLoss);
* the technical verdict is not lowered by dedup (SeverityPreserved);
* the final verdict is the max over the kept findings' effective verdicts and
  the exit code is the model's table at that rank (ExitMatchesVerdict);
* per same-fact pair: the fold keeps an equal verdict (TwinVerdictEqual) and
  the lower-tier-only verdict equals the verdict with the higher tier added
  (EvidenceMonotone). A reasoned restatement (``chk.RESTATEMENTS``) keeps
  the stricter reading instead, and a replay refinement of an opaque header
  reading (``_REFINEMENTS``) may raise the verdict; nothing is xfailed.

No toolchain: changes are constructed; only the dedup step of the pipeline runs.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from abicheck.compare.source_replay_twins import (
    REPLAY_TWINS,
    SOURCE_REPLAY_EVIDENCE,
)
from abicheck.model.change import SYMBOL_VERSION_ALIAS_NOT_RETAINED_MARKER, Change
from abicheck.model.change_catalog.assembled import REGISTRY
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.registry import Verdict
from abicheck.model.snapshot import AbiSnapshot
from abicheck.policy.classification import compute_verdict
from abicheck.policy.dedup_survivors import dedup_survivor
from abicheck.policy.disposition_ledger import Disposition, DispositionLedger
from abicheck.policy.finding_disposition.pipeline import DispositionPipeline
from abicheck.policy.reclassify import ReclassifyRule, effective_verdict_for_change
from abicheck.policy.severity import legacy_exit_code
from abicheck.policy_file import PolicyFile
from abicheck.post_processing import DeduplicateCrossDetector
from abicheck.workflows.snapshot_factory import absent_baseline

_PATH = (
    Path(__file__).resolve().parents[1]
    / "formal"
    / "tla"
    / "check_changekind_decision.py"
)


def _load():
    spec = importlib.util.spec_from_file_location("check_changekind_decision", _PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


chk = _load()
RANKS, EDGES = chk.catalog_edges()
TWINS = chk.catalog_twins()
TIERS = chk.catalog_tiers(RANKS)
_REPLAY_KINDS = {t.replay.value for t in REPLAY_TWINS}
_RANK_VERDICT = {r: Verdict(v) for v, r in chk.VERDICT_RANK.items()}
_NEW = AbiSnapshot(library="lib", version="2.0")


def _rank(kind: ChangeKind | str) -> int:
    """The registry's default verdict rank: the oracle, not the code under test."""
    value = getattr(kind, "value", kind)
    return chk.VERDICT_RANK[REGISTRY.entries[value].default_verdict.name]


def _effective_rank(c: Change) -> int:
    if isinstance(c.effective_verdict, Verdict):
        return chk.VERDICT_RANK[c.effective_verdict.name]
    return _rank(c.kind)


def _run(changes: list[Change]) -> tuple[list[Change], DispositionLedger]:
    """The real dedup step, recorded the way the pipeline records it."""
    ledger = DispositionLedger()
    ctx = DispositionPipeline([DeduplicateCrossDetector()]).run(
        list(changes),
        None,
        _NEW,
        ledger=ledger,
        absent_baseline=absent_baseline("lib"),
    )
    kept = list(ctx.kept)
    for c in kept:
        ledger.record(c, Disposition.GATING, application_point="finalize")
    return kept, ledger


def _change(kind: str, symbol: str, old: str, new: str, replay: bool) -> Change:
    desc = f"{kind} {symbol}"
    if kind == ChangeKind.SYMBOL_VERSION_ALIAS_CHANGED.value:
        desc += f" {SYMBOL_VERSION_ALIAS_NOT_RETAINED_MARKER}"
    return Change(
        kind=ChangeKind(kind),
        symbol=symbol,
        description=desc,
        old_value=old,
        new_value=new,
        evidence_category=SOURCE_REPLAY_EVIDENCE if replay else None,
    )


def _reaches_kept(c: Change, inputs: list[Change], kept_ids: set[int]) -> bool:
    """A model-edge path from *c* to a kept finding, through the run's inputs."""
    frontier, seen = [c], {id(c)}
    while frontier:
        hop = frontier.pop()
        for g in inputs:
            if id(g) in seen or (hop.kind.value, g.kind.value) not in EDGES:
                continue
            if _rank(g.kind) < _rank(hop.kind):
                continue
            if id(g) in kept_ids:
                return True
            seen.add(id(g))
            frontier.append(g)
    return False


def _check_trace(inputs: list[Change], kept: list[Change], ledger) -> None:
    """Map the observed run onto the model's Dedup/Finish steps."""
    input_ids = {id(c) for c in inputs}
    kept_ids = {id(c) for c in kept}
    assert kept_ids <= input_ids, "dedup invented a finding"
    for c in inputs:
        if id(c) in kept_ids:
            continue
        record = ledger.record_for(c)
        # NoSilentLoss: the drop is on the ledger with its rule.
        assert record is not None, c.kind
        assert record.disposition is Disposition.DEDUPLICATED, (c.kind, record)
        link = dedup_survivor(ledger, c)
        if link is not None:
            # Walk the fold chain: every hop is a model edge that does not
            # lower the verdict, through dropped intermediates to a kept one.
            hop, seen = c, {id(c)}
            while link is not None:
                survivor = link[1]
                assert (hop.kind.value, survivor.kind.value) in EDGES  # Dedup
                assert _rank(survivor.kind) >= _rank(hop.kind), (hop.kind, survivor)
                assert id(survivor) in input_ids
                assert id(survivor) not in seen, "fold chain is a cycle"
                seen.add(id(survivor))
                if id(survivor) in kept_ids:
                    break
                record = ledger.record_for(survivor)
                assert record is not None, survivor.kind
                assert record.disposition is Disposition.DEDUPLICATED
                hop, link = survivor, dedup_survivor(ledger, survivor)
            assert id(survivor) in kept_ids, f"{c.kind.value} folds into a lost finding"
        else:
            # An unlinked fold: some chain of model edges through the run's
            # findings, never lowering the rank, must reach a kept one.
            assert _reaches_kept(c, inputs, kept_ids), (
                f"{c.kind.value} folded with no model path to a survivor"
            )
    # SeverityPreserved, on the technical (pre-policy) verdicts.
    assert max((_rank(c.kind) for c in kept), default=0) == max(
        (_rank(c.kind) for c in inputs), default=0
    )


def _check_finish(kept: list[Change]) -> None:
    """Finish: verdict = max over effective verdicts; exit = model table."""
    verdict = compute_verdict(kept)
    expected = max((_effective_rank(c) for c in kept), default=0)
    assert chk.VERDICT_RANK[verdict.name] == expected
    assert legacy_exit_code(verdict) == chk.LEGACY_EXIT[expected]


# --- generated runs -----------------------------------------------------------

_KINDS = sorted(RANKS) + ["func_added", "enum_member_added"]


@st.composite
def _changes(draw) -> list[Change]:
    n = draw(st.integers(min_value=1, max_value=6))
    out = []
    for _ in range(n):
        kind = draw(st.sampled_from(_KINDS))
        replay = kind in _REPLAY_KINDS and draw(st.booleans())
        out.append(
            _change(
                kind,
                draw(st.sampled_from(["alpha", "beta"])),
                draw(st.sampled_from(["alpha", "1"])),
                draw(st.sampled_from(["2", "3"])),
                replay,
            )
        )
    return out


PROPERTY = settings(
    max_examples=200,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)


@PROPERTY
@given(_changes())
def test_real_dedup_run_is_a_model_trace(changes: list[Change]) -> None:
    kept, ledger = _run(changes)
    _check_trace(changes, kept, ledger)
    _check_finish(kept)


@PROPERTY
@given(_changes(), st.data())
def test_reclassified_run_finishes_on_effective_verdicts(
    changes: list[Change], data: st.DataObject
) -> None:
    """Reclassify(f, r): a real ``reclassify:`` rule moves the gate, not the fact."""
    kept, _ledger = _run(changes)
    facts = [(c.kind, c.symbol) for c in kept]
    ranks = [_rank(c.kind) for c in kept]
    picked, sym = data.draw(
        st.sampled_from(sorted({(c.kind.value, c.symbol) for c in kept}))
    )
    to = data.draw(st.integers(1, 4))
    rule = ReclassifyRule(to_verdict=_RANK_VERDICT[to], change_kind=picked, symbol=sym)
    pf = PolicyFile(base_policy="strict_abi", overrides={}, reclassify=[rule])
    effective = [
        chk.VERDICT_RANK[effective_verdict_for_change(c, policy_file=pf).name]
        for c in kept
    ]
    # The rule hits exactly the selected finding; every other finding keeps its fact.
    for c, eff, r in zip(kept, effective, ranks, strict=True):
        assert eff == (to if (c.kind.value, c.symbol) == (picked, sym) else r), (
            c.kind,
            eff,
        )
    # PolicyDoesNotChangeFacts: the findings and their kinds are untouched.
    assert [(c.kind, c.symbol) for c in kept] == facts
    assert [_rank(c.kind) for c in kept] == ranks
    expected = max(effective, default=0)
    verdict = pf.compute_verdict(kept)
    assert chk.VERDICT_RANK[verdict.name] == expected
    assert legacy_exit_code(verdict) == chk.LEGACY_EXIT[expected]


def test_a_two_step_unlinked_fold_is_a_model_trace() -> None:
    """ELF-only -> visibility -> deletion on one symbol: two folds, no direct
    edge from the first to the last, and no recorded survivor link."""
    kinds = ("func_removed_elf_only", "func_visibility_changed", "func_deleted")
    assert all(k in RANKS for k in kinds)
    inputs = [_change(k, "alpha", "alpha", "2", replay=False) for k in kinds]
    kept, ledger = _run(inputs)
    assert [c.kind.value for c in kept] == ["func_deleted"]
    assert (kinds[0], kinds[2]) not in EDGES
    assert (kinds[0], kinds[1]) in EDGES and (kinds[1], kinds[2]) in EDGES
    _check_trace(inputs, kept, ledger)
    _check_finish(kept)


# --- same-fact pairs ---------------------------------------------------------


def _pair_inputs(a: str, b: str) -> list[Change]:
    """Two copies of one fact, built so the real fold can match them."""
    lo, hi = sorted((a, b), key=lambda k: TIERS[k])
    return [
        _change(lo, "alpha", "alpha", "2", replay=TIERS[lo] == chk.TIER_REPLAY),
        _change(hi, "alpha", "alpha", "2", replay=TIERS[hi] == chk.TIER_REPLAY),
    ]


#: Replay kinds that refine an opaque header reading into a proven, stricter
#: one: the replay tier knows more, so the verdict may rise (never fall).
_REFINEMENTS = {(ChangeKind.CONCEPT_TIGHTENED, ChangeKind.CONCEPT_CONSTRAINT_CHANGED)}


def _twin_edge_params() -> list:
    return [
        pytest.param(d, s, id=f"{d}->{s}") for d, s in sorted(EDGES) if (d, s) in TWINS
    ]


@pytest.mark.parametrize(("dropped", "survivor"), _twin_edge_params())
def test_same_fact_fold_keeps_an_equal_verdict(dropped: str, survivor: str) -> None:
    """TwinVerdictEqual, on the real fold."""
    inputs = _pair_inputs(dropped, survivor)
    kept, ledger = _run(inputs)
    if len(kept) != 1:
        pytest.skip("the constructed pair does not trigger this fold")
    _check_trace(inputs, kept, ledger)
    gone = next(c for c in inputs if c is not kept[0])
    if (dropped, survivor) in chk.RESTATEMENTS:
        assert _rank(gone.kind) < _rank(kept[0].kind)
    else:
        assert _rank(gone.kind) == _rank(kept[0].kind)


def _replay_pair_params() -> list:
    out = []
    for twin in REPLAY_TWINS:
        for header in sorted(twin.header, key=lambda k: k.value):
            if header is twin.replay:
                continue
            out.append(
                pytest.param(
                    twin.replay, header, id=f"{twin.replay.value}+{header.value}"
                )
            )
    return out


@pytest.mark.parametrize(("replay", "header"), _replay_pair_params())
def test_adding_the_replay_tier_does_not_rerate_a_header_fact(
    replay: ChangeKind, header: ChangeKind
) -> None:
    """EvidenceMonotone: the L2 run and the L4 run agree on this fact's verdict."""
    header_only = [_change(header.value, "alpha", "alpha", "2", replay=False)]
    with_replay = [
        *[_change(header.value, "alpha", "alpha", "2", replay=False)],
        _change(replay.value, "alpha", "alpha", "2", replay=True),
    ]
    low, _ = _run(header_only)
    full, ledger = _run(with_replay)
    _check_trace(with_replay, full, ledger)
    # The two copies fold to one: the other is DEDUPLICATED onto the survivor.
    assert len(full) == 1, [c.kind.value for c in full]
    gone = next(c for c in with_replay if c is not full[0])
    record = ledger.record_for(gone)
    assert record is not None and record.disposition is Disposition.DEDUPLICATED
    link = dedup_survivor(ledger, gone)
    assert link is not None and link[1] is full[0]
    if (replay, header) in _REFINEMENTS:
        rank = chk.VERDICT_RANK
        assert rank[compute_verdict(full).name] > rank[compute_verdict(low).name]
    else:
        assert compute_verdict(full) is compute_verdict(low)
