"""Static invariants of the ChangeKind decision graph not covered elsewhere.

Already covered, and not repeated here: the four verdict sets are disjoint and
cover ``ChangeKind`` (``test_architecture_conformance``); every kind has a
producing detector or is listed outside the registry
(``test_detector_kind_map``); relation targets exist, are not self-loops and
``implies`` is acyclic (``validate_catalog``, exercised by
``test_change_kind_observability_complete``); the legacy verdict -> exit table
values (``test_exit_code_integrity``); dynamic dedup keeps a stricter-or-equal
survivor for generated inputs (``test_finding_dedup_properties``).

What this file adds is the catalog-wide, input-independent view: every kind
pair the code can fold (declared relations *and* the hand-written fold tables
of ``compare/finding_dedup.py``) is checked once, so a new table entry that
would let a weaker finding swallow a stronger one fails here without needing a
generator that happens to produce it.
"""

from __future__ import annotations

import pytest

from abicheck import checker_policy as cp
from abicheck.compare import finding_dedup as fd
from abicheck.model.change_catalog.assembled import REGISTRY
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.registry import Verdict
from abicheck.policy.severity import (
    _CATEGORY_EXIT_CODES,
    PRESET_DEFAULT,
    PRESET_INFO_ONLY,
    PRESET_STRICT,
    IssueCategory,
    SeverityLevel,
    classify_change,
    compute_exit_code,
    legacy_exit_code,
)

#: Severity order, written out rather than read from the enum's declaration order.
RANK = {
    Verdict.NO_CHANGE: 0,
    Verdict.COMPATIBLE: 1,
    Verdict.COMPATIBLE_WITH_RISK: 2,
    Verdict.API_BREAK: 3,
    Verdict.BREAKING: 4,
}
ENTRIES = REGISTRY.entries


def _verdict(kind: str | ChangeKind) -> Verdict:
    value = kind.value if isinstance(kind, ChangeKind) else kind
    return ENTRIES[value].default_verdict


def _fold_edges() -> dict[tuple[str, str], str]:
    """``{(dropped kind, survivor kind): source}`` for every fold the code makes."""
    edges: dict[tuple[str, str], str] = {}
    for kind, meta in ENTRIES.items():
        for sub in meta.relations.subsumed_by:
            edges[(kind, sub.kind)] = "registry subsumed_by"
    for survivor, dropped in fd._EXPORT_LOSS_ELF_ONLY_PARTNER.items():
        edges[(dropped.value, survivor.value)] = "_EXPORT_LOSS_ELF_ONLY_PARTNER"
    for d in fd._DELETION_CONSEQUENCE_KINDS:
        for p in fd._DELETION_PRIMARY_KINDS:
            edges[(d.value, p.value)] = "_DELETION_CONSEQUENCE_KINDS"
    edges[(ChangeKind.VAR_VALUE_CHANGED.value, ChangeKind.CONSTANT_CHANGED.value)] = (
        "_drop_constant_value_restatements"
    )
    edges[
        (
            ChangeKind.SYMBOL_VERSION_ALIAS_CHANGED.value,
            ChangeKind.SYMBOL_MOVED_VERSION_NODE.value,
        )
    ] = "alias-change / node-move fold"
    return edges


FOLD_EDGES = _fold_edges()


# --- verdict sets are derived from default_verdict, one set per kind ---------


@pytest.mark.parametrize(
    ("kinds", "verdict"),
    [
        (cp.BREAKING_KINDS, Verdict.BREAKING),
        (cp.API_BREAK_KINDS, Verdict.API_BREAK),
        (cp.RISK_KINDS, Verdict.COMPATIBLE_WITH_RISK),
        (cp.COMPATIBLE_KINDS, Verdict.COMPATIBLE),
    ],
)
def test_verdict_set_is_exactly_the_kinds_with_that_default(
    kinds: frozenset[ChangeKind], verdict: Verdict
) -> None:
    expected = {k for k in ChangeKind if _verdict(k) is verdict}
    assert set(kinds) == expected


def test_no_kind_defaults_to_no_change() -> None:
    assert not [k for k in ChangeKind if _verdict(k) is Verdict.NO_CHANGE]


def test_compatible_subcategories_partition_compatible_kinds() -> None:
    subs = (cp.ADDITION_KINDS, cp.INFORMATIONAL_KINDS, cp.QUALITY_KINDS)
    for i, a in enumerate(subs):
        for b in subs[i + 1 :]:
            assert not (a & b)
    assert set().union(*subs) == set(cp.COMPATIBLE_KINDS)


_CATEGORY_FOR_VERDICT = {
    Verdict.BREAKING: {IssueCategory.ABI_BREAKING},
    Verdict.API_BREAK: {IssueCategory.POTENTIAL_BREAKING},
    Verdict.COMPATIBLE_WITH_RISK: {IssueCategory.POTENTIAL_BREAKING},
    Verdict.COMPATIBLE: {
        IssueCategory.ADDITION,
        IssueCategory.INFORMATIONAL,
        IssueCategory.QUALITY_ISSUES,
    },
}


@pytest.mark.parametrize("kind", list(ChangeKind), ids=lambda k: k.value)
def test_issue_category_agrees_with_default_verdict(kind: ChangeKind) -> None:
    """No kind reaches classify_change's fail-safe fallback or a mismatched bucket."""
    assert classify_change(kind) in _CATEGORY_FOR_VERDICT[_verdict(kind)]


# --- relations and folds -------------------------------------------------------


def test_twin_shares_and_variant_never_exceeds_the_canonical_verdict() -> None:
    """ADR-093 D4: a ``same_event_as`` twin has its target's verdict (also
    enforced by ``validate_catalog``). A ``variant_of`` kind is the same fact
    read with other evidence; ADR-093 does not require an equal verdict there,
    but weaker evidence may only narrow a conclusion (AGENTS.md "Weaker
    evidence narrows conclusions"), so a variant is never stricter than its
    canonical kind."""
    bad = []
    for k, m in ENTRIES.items():
        twin, variant = m.relations.same_event_as, m.relations.variant_of
        if twin is not None and _verdict(twin) is not m.default_verdict:
            bad.append((k, "same_event_as", twin))
        if variant is not None and RANK[m.default_verdict] > RANK[_verdict(variant)]:
            bad.append((k, "variant_of", variant))
    assert not bad


def test_every_fold_edge_names_existing_distinct_kinds() -> None:
    for (dropped, survivor), source in FOLD_EDGES.items():
        assert dropped in ENTRIES, source
        assert survivor in ENTRIES, source
        assert dropped != survivor, source


def test_fold_graph_is_acyclic() -> None:
    """No kind can fold, directly or transitively, into a kind that folds into it."""
    succ: dict[str, set[str]] = {}
    for dropped, survivor in FOLD_EDGES:
        succ.setdefault(dropped, set()).add(survivor)

    def reach(start: str) -> set[str]:
        seen: set[str] = set()
        stack = [start]
        while stack:
            for nxt in succ.get(stack.pop(), ()):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        return seen

    assert not [k for k in succ if k in reach(k)]


def test_fold_never_lowers_severity() -> None:
    """Every fold keeps a survivor whose default verdict is >= the dropped one's."""
    weaker = [
        (d, _verdict(d).name, s, _verdict(s).name, src)
        for (d, s), src in FOLD_EDGES.items()
        if RANK[_verdict(s)] < RANK[_verdict(d)]
    ]
    assert not weaker


def _replay_twin_edges() -> dict[tuple[str, str], str]:
    """``{(dropped, survivor): owner}`` for every pair
    ``compare/source_replay_twins.REPLAY_TWINS`` may collapse, read from the
    table itself (``owner`` names the survivor)."""
    from abicheck.compare.source_replay_twins import REPLAY_TWINS

    edges: dict[tuple[str, str], str] = {}
    for twin in REPLAY_TWINS:
        for header in twin.header:
            if header is twin.replay:
                continue
            pair = (
                (twin.replay.value, header.value)
                if twin.owner == "header"
                else (header.value, twin.replay.value)
            )
            edges[pair] = f"REPLAY_TWINS owner={twin.owner}"
    return edges


#: Replay-twin folds observed to drop a stricter finding for a weaker one
#: (the all-levels sweep of 2026-12-05).
_REPLAY_TWIN_LOWERING = {
    ("default_argument_changed", "param_default_value_changed"),
    ("concept_tightened", "concept_constraint_changed"),
}


def _replay_twin_lowering() -> set[tuple[str, str]]:
    return {
        (d, s)
        for (d, s) in _replay_twin_edges()
        if RANK[_verdict(s)] < RANK[_verdict(d)]
    }


@pytest.mark.known_gap_canary
def test_replay_twin_lowering_folds_are_exactly_the_recorded_ones() -> None:
    """Known gap (docs/contribute/known-gaps.md, "Source-replay twins disagree
    on the verdict"): a replay finding and the header finding it restates are
    one fact, so the fold must never keep the weaker verdict. These pairs do.
    A new such pair fails here; fixing a recorded one fails here too: then
    drop it from ``_REPLAY_TWIN_LOWERING`` and close the entry once empty."""
    assert _replay_twin_lowering() == _REPLAY_TWIN_LOWERING


def test_dedup_category_members_share_one_default_verdict() -> None:
    """Inside a dedup category any copy may survive (first occurrence or
    _DEDUP_PREFERENCE), so all members must carry the same verdict."""
    by_cat: dict[str, set[Verdict]] = {}
    for kind, cat in fd.DEDUP_CATEGORY_BY_KIND.items():
        by_cat.setdefault(cat, set()).add(_verdict(kind))
    assert {c: v for c, v in by_cat.items() if len(v) > 1} == {}


# --- verdict -> exit code ------------------------------------------------------


def test_legacy_exit_code_is_monotone_in_verdict_severity() -> None:
    order = sorted(RANK, key=RANK.__getitem__)
    codes = [legacy_exit_code(v) for v in order]
    assert codes == sorted(codes)


def test_category_exit_codes_are_monotone_in_category_severity() -> None:
    c = _CATEGORY_EXIT_CODES
    assert c[IssueCategory.ABI_BREAKING] > c[IssueCategory.POTENTIAL_BREAKING]
    assert c[IssueCategory.POTENTIAL_BREAKING] > c[IssueCategory.QUALITY_ISSUES]
    assert c[IssueCategory.QUALITY_ISSUES] >= c[IssueCategory.INFORMATIONAL]


class _Finding:
    def __init__(self, kind: ChangeKind) -> None:
        self.kind = kind


@pytest.mark.parametrize("kind", list(ChangeKind), ids=lambda k: k.value)
def test_severity_presets_bracket_the_legacy_exit(kind: ChangeKind) -> None:
    """Per kind: info-only <= default <= legacy-or-stricter <= strict.

    ``default`` deliberately gates only ``abi_breaking`` (docs/reference/
    exit-codes.md), so it may be below legacy for API_BREAK kinds; ``strict``
    must never gate less than the legacy scheme, and BREAKING agrees in both.
    """
    finding = [_Finding(kind)]
    legacy = legacy_exit_code(_verdict(kind))
    info = compute_exit_code(finding, PRESET_INFO_ONLY)
    default = compute_exit_code(finding, PRESET_DEFAULT)
    strict = compute_exit_code(finding, PRESET_STRICT)
    assert info <= default <= strict
    assert strict >= legacy
    if _verdict(kind) is Verdict.BREAKING:
        assert default == legacy == 4


def test_severity_exit_is_the_max_over_findings() -> None:
    """Aggregation is a max: adding a finding never lowers the exit code."""
    kinds = [
        ChangeKind.FUNC_ADDED,
        ChangeKind.FUNC_BECAME_INLINE,
        ChangeKind.CONSTANT_CHANGED,
        ChangeKind.FUNC_REMOVED,
    ]
    for cfg in (PRESET_DEFAULT, PRESET_STRICT):
        singles = [compute_exit_code([_Finding(k)], cfg) for k in kinds]
        assert compute_exit_code([_Finding(k) for k in kinds], cfg) == max(singles)
    assert (
        PRESET_STRICT.level_for(IssueCategory.POTENTIAL_BREAKING) is SeverityLevel.ERROR
    )
