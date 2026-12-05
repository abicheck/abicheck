"""formal/tla/ChangeKindDecision.tla's Python BFS, run on the real catalog.

The BFS (``check_changekind_decision.py``) is an independent transcription of
the TLA+ spec. Pinned here: the MC subset's constants match the registry, the
reachable state count matches TLC's (159219 for ChangeKindDecision_ok.cfg),
every seeded mutant is caught by the invariant it targets, and every real fold
edge passes the model on its own.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from abicheck.model.change_catalog.assembled import REGISTRY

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


def test_mc_subset_constants_are_the_registry_values() -> None:
    ranks, edges = chk.catalog_edges()
    for kind, rank in chk.MC_VERDICT.items():
        assert chk.VERDICT_RANK[REGISTRY.entries[kind].default_verdict.name] == rank
    assert chk.MC_EDGES <= edges


def test_mc_subset_holds_with_tlc_state_count() -> None:
    n, inv, _ = chk.Model(3, chk.MC_VERDICT, chk.MC_EDGES).check()
    assert (n, inv) == (159219, None)


@pytest.mark.parametrize(
    ("mutant", "edges", "expected"),
    [
        ("none", "weak", "SeverityPreserved"),
        ("unrecorded_dedup", "mc", "NoSilentLoss"),
        ("silent_suppress", "mc", "NoSilentLoss"),
        ("policy_rewrites_fact", "mc", "PolicyDoesNotChangeFacts"),
        ("exit_from_facts", "mc", "ExitMatchesVerdict"),
    ],
)
def test_seeded_mutant_is_caught(mutant: str, edges: str, expected: str) -> None:
    e = chk.MC_WEAK_EDGES if edges == "weak" else chk.MC_EDGES
    _n, inv, trace = chk.Model(3, chk.MC_VERDICT, e, mutant=mutant).check()
    assert inv == expected
    assert trace[0][0] == "dedup"


def test_non_monotone_exit_table_is_caught() -> None:
    _n, inv, _ = chk.Model(
        2, chk.MC_VERDICT, chk.MC_EDGES, exit_of=(0, 0, 0, 4, 2)
    ).check()
    assert inv == "ExitMonotone"


def test_every_real_fold_edge_satisfies_the_model() -> None:
    ranks, edges = chk.catalog_edges()
    assert len(edges) >= 10
    bad = []
    for d, s in sorted(edges):
        _n, inv, _ = chk.Model(3, {d: ranks[d], s: ranks[s]}, {(d, s)}).check()
        if inv:
            bad.append((d, s, inv))
    assert bad == []


def test_all_real_fold_edges_together_with_two_findings() -> None:
    ranks, edges = chk.catalog_edges()
    n, inv, _ = chk.Model(2, ranks, edges).check()
    assert inv is None
    assert n > len(ranks) ** 2
