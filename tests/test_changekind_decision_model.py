"""formal/tla/ChangeKindDecision.tla's Python BFS, run on the real catalog.

The BFS (``check_changekind_decision.py``) is an independent transcription of
the TLA+ spec. Pinned here: the MC subset's constants match the registry, the
reachable state count matches TLC's (1056212 for ChangeKindDecision_ok.cfg),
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
    assert chk.MC_TWINS <= set(chk.catalog_twins())
    assert chk.catalog_tiers(chk.MC_VERDICT) == chk.MC_TIER


def test_mc_subset_holds_with_tlc_state_count() -> None:
    n, inv, _ = chk.mc_model("none").check()
    assert (n, inv) == (1056212, None)


@pytest.mark.parametrize(
    ("cfg", "expected"),
    [
        ("weak", "SeverityPreserved"),
        ("unrecorded_dedup", "NoSilentLoss"),
        ("silent_suppress", "NoSilentLoss"),
        ("policy_rewrites_fact", "PolicyDoesNotChangeFacts"),
        ("exit_from_facts", "ExitMatchesVerdict"),
        ("escalate", "EvidenceMonotone"),
        ("lower", "TwinVerdictEqual"),
    ],
)
def test_seeded_mutant_is_caught(cfg: str, expected: str) -> None:
    _n, inv, trace = chk.mc_model(cfg).check()
    assert inv == expected
    assert trace[0][0] == "dedup"


def test_escalating_twin_is_invisible_to_the_one_sided_invariants() -> None:
    """The defect class the one-sided model missed: the stronger copy survives,
    so SeverityPreserved holds; only the two-sided invariants see it."""
    one_sided = tuple(
        i for i in chk.INVARIANTS if i not in ("EvidenceMonotone", "TwinVerdictEqual")
    )
    m = chk.mc_model("escalate")
    m.invariants = one_sided
    assert m.check()[1] is None


def test_non_monotone_exit_table_is_caught() -> None:
    _n, inv, _ = chk.Model(
        2, chk.MC_VERDICT, chk.MC_EDGES, exit_of=(0, 0, 0, 4, 2)
    ).check()
    assert inv == "ExitMonotone"


def _unequal_twin_edges() -> set[tuple[str, str]]:
    ranks, edges = chk.catalog_edges()
    twins = chk.catalog_twins()
    return {(d, s) for d, s in edges if (d, s) in twins and ranks[d] != ranks[s]}


def test_every_unequal_twin_is_a_reasoned_restatement() -> None:
    assert _unequal_twin_edges() <= set(chk.RESTATEMENTS)


@pytest.mark.parametrize(("dropped", "survivor"), sorted(chk.RESTATEMENTS))
def test_a_restatement_keeps_the_stricter_reading(dropped: str, survivor: str) -> None:
    ranks, edges = chk.catalog_edges()
    assert (dropped, survivor) in edges, "stale entry: the fold is gone"
    assert ranks[survivor] > ranks[dropped]


def _edge_params() -> list:
    _ranks, edges = chk.catalog_edges()
    return [pytest.param(d, s, id=f"{d}->{s}") for d, s in sorted(edges)]


@pytest.mark.parametrize(("dropped", "survivor"), _edge_params())
def test_every_real_fold_edge_satisfies_the_model(dropped: str, survivor: str) -> None:
    assert chk.check_catalog_pair(dropped, survivor) is None


def test_all_real_fold_edges_together_with_two_findings() -> None:
    """All edges at once, one-sided invariants (the twin ones are per edge above)."""
    ranks, edges = chk.catalog_edges()
    n, inv, _ = chk.Model(2, ranks, edges).check()
    assert inv is None
    assert n > len(ranks) ** 2


def _tla_pairs(text: str, name: str) -> frozenset[tuple[str, str]]:
    """The <<"a", "b">> tuples written literally in definition *name*."""
    import re

    body = re.search(rf"^{name} ==(.*?)(?=^\w+ ==|^=+)", text, re.M | re.S)
    assert body, name
    return frozenset(re.findall(r'<<"(\w+)",\s*"(\w+)">>', body.group(1)))


def test_tla_fixture_is_the_python_fixture_edge_for_edge() -> None:
    """The state count cannot tell a reversed edge between two equal-rank,
    equal-tier kinds; compare the directed constants themselves (review)."""
    import re

    text = (_PATH.parent / "MC_ChangeKindDecision.tla").read_text()
    assert _tla_pairs(text, "MCEdges") == chk.MC_EDGES
    assert _tla_pairs(text, "MCTwins") == chk.MC_TWINS
    assert re.search(r"^MCWeakEdges == MCEdges \\cup", text, re.M)
    assert _tla_pairs(text, "MCWeakEdges") | chk.MC_EDGES == chk.MC_WEAK_EDGES
    tier_cases = dict(
        re.findall(
            r'k = "(\w+)"\s*->\s*(\d)', text.split("MCTierOf ==")[1].split("\n")[0]
        )
    )
    tier_other = int(re.search(r"MCTierOf ==.*OTHER\s*->\s*(\d)\]", text).group(1))
    assert {
        k: int(tier_cases.get(k, tier_other)) for k in chk.MC_VERDICT
    } == chk.MC_TIER
    cases = dict(re.findall(r'k = "(\w+)"\s*->\s*(\d)', text.split("MCTierOf")[0]))
    other = int(re.search(r"OTHER\s*->\s*(\d)\]", text).group(1))
    tla_verdict = {k: int(cases.get(k, other)) for k in chk.MC_VERDICT}
    assert tla_verdict == chk.MC_VERDICT


@pytest.mark.parametrize("mode", chk.MODES)
def test_only_breaks_accept_lifts_an_acknowledged_break_off_the_gate(mode: str) -> None:
    """Acknowledge keeps gating in the default mode. Under ``breaks: accept``
    an acknowledged API_BREAK or BREAKING finding is accepted and leaves the
    gate; it never stays acknowledged-and-gating, as
    ``policy/disposition_acknowledgment`` records it NON_GATING (review,
    2026-12-05). Any other acknowledged finding still gates."""
    m = chk.mc_model("none", n_findings=1)
    marks: dict[int, set[str]] = {}
    for s in m.initial_states():
        if s[-1] != mode:
            continue
        policy = next(t for t in m.successors(s) if t[0] == "policy")
        rank = policy[6][0]
        for t in m.successors(policy):
            if t[0] == "policy" and t[5][0] in ("acknowledged", "accepted"):
                marks.setdefault(rank, set()).add(t[5][0])
                # Finish from the acknowledged state: it still gates.
                done = next(u for u in m.successors(t) if u[0] == "done")
                expected = 0 if t[5][0] == "accepted" else rank
                assert done[7] == chk.LEGACY_EXIT[expected]
    # Independent oracle: API_BREAK (3) and BREAKING (4) are the acceptable
    # ranks, and every nonzero rank must get a disposition.
    assert set(marks) == {r for r in set(chk.MC_VERDICT.values()) if r}
    for rank, seen in marks.items():
        acceptable = mode == "accept" and rank in {3, 4}
        assert seen == ({"accepted"} if acceptable else {"acknowledged"})
    assert set(marks) >= {1, 3, 4}


def _most_folds_into_one(m, kinds: tuple[str, str, str]) -> int:
    """The most copies the dedup phase can fold away from *kinds*."""
    start = next(s for s in m.initial_states() if s[1] == kinds and s[-1] == "default")
    frontier, best = [start], 0
    while frontier:
        s = frontier.pop()
        best = max(best, len(s[3]))
        frontier.extend(t for t in m.successors(s) if t[0] == "dedup")
    return best


@pytest.mark.parametrize(
    ("tiers", "replay_pairs", "folded"),
    [
        ({"a": 1, "b": 1}, None, 2),  # same tier, derived: not a replay pair
        ({"a": 2, "b": 1}, None, 1),  # cross tier, derived: a replay pair
        ({"a": 0, "b": 1}, set(), 2),  # cross tier but declared not replay
        ({"a": 1, "b": 1}, {("a", "b")}, 1),  # declared replay
    ],
)
def test_only_a_replay_pair_folds_one_for_one(
    tiers: dict[str, int], replay_pairs: set | None, folded: int
) -> None:
    """A replay twin absorbs one copy; every other fold absorbs every copy."""
    m = chk.Model(
        3,
        {"a": 4, "b": 4},
        {("a", "b")},
        tier_of=tiers,
        twins={("a", "b")},
        replay_pairs=replay_pairs,
    )
    assert _most_folds_into_one(m, ("a", "a", "b")) == folded


def test_catalog_restated_replay_pair_still_folds_one_for_one() -> None:
    """concept_constraint_changed/concept_tightened is a RESTATEMENTS entry
    (its verdicts differ, so it leaves Twins) yet a REPLAY_TWINS pair: one
    header copy absorbs one replay copy (review, 2026-12-05)."""
    d, s = "concept_constraint_changed", "concept_tightened"
    assert (d, s) in chk.RESTATEMENTS and (d, s) in chk.replay_twin_edges()
    m = chk.catalog_pair_model(d, s)
    assert (d, s) not in m.twins and (d, s) in m.replay_pairs
    assert _most_folds_into_one(m, (d, d, s)) == 1


def test_catalog_elf_only_pair_absorbs_every_copy() -> None:
    """The real ELF-only/visibility pair sits on two tiers (binary, header),
    yet ``finding_dedup`` drops every ELF-only copy of the symbol; only
    REPLAY_TWINS pair one for one (review, 2026-12-05)."""
    from abicheck.compare import finding_dedup as fd

    elf, vis = "func_removed_elf_only", "func_visibility_changed"
    assert {
        (k.value, v.value) for k, v in fd._EXPORT_LOSS_ELF_ONLY_PARTNER.items()
    } >= {(vis, elf)}
    m = chk.catalog_pair_model(elf, vis)
    assert m.tier_of[elf] != m.tier_of[vis]
    assert (elf, vis) in m.twins and (elf, vis) not in m.replay_pairs
    assert _most_folds_into_one(m, (elf, elf, vis)) == 2


def test_every_replay_twin_fold_is_one_for_one_in_the_catalog_model() -> None:
    checked = 0
    for d, s in chk.replay_twin_edges():
        m = chk.catalog_pair_model(d, s)
        assert (d, s) in m.replay_pairs  # RESTATEMENTS entries included
        if d != s:  # a self-pair is an exact-copy fold, not a replay row
            assert _most_folds_into_one(m, (d, d, s)) == 1
        checked += 1
    assert checked


def test_replay_rows_pair_one_for_one_each_on_its_own() -> None:
    """Two copies of one REPLAY_TWINS row cannot both fold into one survivor;
    copies from two different rows each fold into it (review)."""
    edges = {("a", "g"), ("b", "g")}
    tiers = {"a": 1, "b": 1, "g": 1}
    verdict = {"a": 4, "b": 4, "g": 4}
    m = chk.Model(
        3,
        verdict,
        edges,
        tier_of=tiers,
        twins=edges,
        replay_pairs={q for e in edges for q in (e, e[::-1])},
        replay_kinds=set(),
    )
    assert _most_folds_into_one(m, ("a", "a", "g")) == 1
    assert _most_folds_into_one(m, ("a", "b", "g")) == 2


def test_a_reclassified_break_is_accepted_or_still_gates() -> None:
    """A finding reclassified to BREAKING exits 0 once accepted under
    ``breaks: accept`` and exits 4 when left unacknowledged (review)."""
    m = chk.mc_model("none", n_findings=1)
    seen = {"accept": False, "default": False}
    from_one = set()
    for s in m.initial_states():
        mode = s[-1]
        policy = next(t for t in m.successors(s) if t[0] == "policy")
        start = policy[6][0]
        for r in m.successors(policy):
            if r[0] != "policy" or r[5][0] != "reclassified" or r[6][0] != 4:
                continue
            nexts = list(m.successors(r))
            done = next(u for u in nexts if u[0] == "done")
            assert done[7] == chk.LEGACY_EXIT[4]  # unacknowledged: gates
            accepted = [u for u in nexts if u[0] == "policy" and u[5][0] == "accepted"]
            if mode == "accept":
                assert accepted
                fin = next(u for u in m.successors(accepted[0]) if u[0] == "done")
                assert fin[7] == chk.LEGACY_EXIT[0]
            else:
                assert not accepted
            seen[mode] = True
            if start == 1:
                from_one.add(mode)
    assert all(seen.values())
    assert from_one == {"accept", "default"}  # the rank-1 -> rank-4 path
