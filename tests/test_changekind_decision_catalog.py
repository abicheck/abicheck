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


def _replay_twin_pairs() -> set[tuple[str, str]]:
    """Every (replay kind, header kind) pair ``REPLAY_TWINS`` may fold."""
    from abicheck.compare.source_replay_twins import REPLAY_TWINS

    return {
        (twin.replay.value, header.value)
        for twin in REPLAY_TWINS
        for header in twin.header
        if header is not twin.replay
    }


#: Replay twins whose replay kind is stricter than the header/binary kind it
#: restates, each because the weaker kind is that tier's explicit "could not
#: classify" reading, so source evidence refines it (AGENTS.md "Weaker evidence
#: narrows conclusions"). Any other such pair lets the verdict of one fact rise
#: just because source evidence was supplied.
_REFINEMENT_TWINS = {
    # model/concept_constraint.py classifies both tiers; CONCEPT_CONSTRAINT_CHANGED
    # (RISK) is its reading when a side's constraint is opaque or rewritten.
    ("concept_tightened", "concept_constraint_changed"): "opaque side reads as RISK",
}


def test_source_evidence_never_escalates_a_restated_fact() -> None:
    """A replay finding restates a fact the header/binary tier already reports,
    and that tier is always present when replay runs. The fold keeps the
    stricter copy (``_pair_one_twin``), so a replay kind stricter than its twin
    makes the verdict rise with the evidence level: L2 says one thing, L4
    another, about the same edit (2026-12-05: default_argument_changed was
    API_BREAK beside param_default_value_changed's COMPATIBLE). A weaker replay
    kind is harmless: the stronger tier copy survives."""
    escalating = {
        (r, h) for r, h in _replay_twin_pairs() if RANK[_verdict(r)] > RANK[_verdict(h)]
    }
    assert escalating == set(_REFINEMENT_TWINS)


@pytest.mark.parametrize("pair", sorted(_REFINEMENT_TWINS))
def test_refinement_twins_refine_a_risk_reading(pair: tuple[str, str]) -> None:
    """A tolerated escalating twin refines the lower tier's RISK reading."""
    assert _verdict(pair[1]) is Verdict.COMPATIBLE_WITH_RISK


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


# --- the model's edge extraction covers every fold table in code ---------------

import ast  # noqa: E402
import importlib  # noqa: E402
import importlib.util  # noqa: E402
import re  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

_ROOT = Path(__file__).resolve().parents[1]
_FOLD_NAME = re.compile(
    r"DEDUP|TWIN|PARTNER|RESTATE|FOLD|CONSEQUENCE|PRIMARY|SUBSUM|EQUIVALENT"
    r"|REDUNDAN|DERIVED|SAME_FACT|DUPLICATE|FACET|REPLAY_ONLY|INDEPENDENT"
)


def _load_checker():
    path = _ROOT / "formal" / "tla" / "check_changekind_decision.py"
    spec = importlib.util.spec_from_file_location("check_changekind_decision", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_chk = _load_checker()


def _is_kind_pair_map(node: ast.expr) -> bool:
    """A dict literal whose keys and values both spell ``ChangeKind.X``."""

    def kind(e: ast.expr | None) -> bool:
        return (
            isinstance(e, ast.Attribute)
            and isinstance(e.value, ast.Name)
            and e.value.id == "ChangeKind"
        )

    return (
        isinstance(node, ast.Dict)
        and bool(node.keys)
        and all(kind(k) and kind(v) for k, v in zip(node.keys, node.values))
    )


def _fold_tables_in_code() -> set[str]:
    found: set[str] = set()
    for pkg in ("compare", "policy"):
        for path in sorted((_ROOT / "abicheck" / pkg).rglob("*.py")):
            module = ".".join(path.relative_to(_ROOT).with_suffix("").parts)
            for node in ast.parse(path.read_text(encoding="utf-8")).body:
                if isinstance(node, ast.Assign) and len(node.targets) == 1:
                    target, value = node.targets[0], node.value
                elif isinstance(node, ast.AnnAssign) and node.value is not None:
                    target, value = node.target, node.value
                else:
                    continue
                if not isinstance(target, ast.Name):
                    continue
                name = target.id
                if not name.lstrip("_")[:1].isupper() or not name.isupper():
                    continue
                src = ast.unparse(value)
                mentions_kind = "ChangeKind" in src or "SUBSUMED_BY" in src
                if (_FOLD_NAME.search(name) and mentions_kind) or _is_kind_pair_map(
                    value
                ):
                    found.add(f"{module}.{name}")
                # Kind-slug category tables ("func_removed": "func_removal").
                if _FOLD_NAME.search(name) and isinstance(value, ast.Dict):
                    found.add(f"{module}.{name}")
    return found


def test_every_fold_table_in_code_is_read_or_classified_by_the_model() -> None:
    """A new module-level table that folds or pairs kinds must be added to
    ``check_changekind_decision.FOLD_TABLES`` (and read by ``catalog_edges`` /
    ``catalog_twins`` when it is ``same_fact``/``consequence``)."""
    missing = _fold_tables_in_code() - set(_chk.FOLD_TABLES)
    assert missing == set()


def test_classified_fold_tables_exist() -> None:  # test-quality: ok stale entry check
    for dotted in _chk.FOLD_TABLES:
        module, name = dotted.rsplit(".", 1)
        assert hasattr(importlib.import_module(module), name), dotted


def _pairs_of(dotted: str) -> set[tuple[str, str]]:
    """The kind pairs a same-fact table states, read straight off the table."""
    module, name = dotted.rsplit(".", 1)
    table = getattr(importlib.import_module(module), name)
    val = lambda k: getattr(k, "value", k)  # noqa: E731
    if name == "REPLAY_TWINS":
        return {
            (t.replay.value, h.value)
            for t in table
            for h in t.header
            if h is not t.replay
        }
    if name == "_SUBSUMED_AST_KINDS":
        return {(val(k), val(s)) for k, subs in table.items() for s in subs}
    first = next(iter(table.values()))
    # A ChangeKind is a StrEnum, so a kind-valued table is a direct map, not a
    # category table, even though its values are strings.
    if isinstance(first, str) and not isinstance(first, ChangeKind):
        return {
            (val(a), val(b))
            for a, ca in table.items()
            for b, cb in table.items()
            if ca == cb and a != b
        }
    return {(val(k), val(v)) for k, v in table.items()}


@pytest.mark.parametrize(
    "dotted",
    sorted(t for t, c in _chk.FOLD_TABLES.items() if c == "same_fact"),
)
def test_every_same_fact_entry_is_a_model_twin(dotted: str) -> None:
    twins = _chk.catalog_twins()
    pairs = _pairs_of(dotted)
    assert pairs, f"{dotted} states no pair: the check would be vacuous"
    assert pairs - set(twins) == set()


def test_every_replay_twin_and_consequence_entry_is_a_model_fold_edge() -> None:
    _ranks, edges = _chk.catalog_edges()
    for d, s in _chk.replay_twin_edges():
        assert (d, s) in edges
    for d in fd._DELETION_CONSEQUENCE_KINDS:
        for p in fd._DELETION_PRIMARY_KINDS:
            assert (d.value, p.value) in edges
    for pair in _chk.INLINE_FOLDS.values():
        assert pair in edges


def test_replay_twin_edges_follow_the_runtime_survivor_rule() -> None:
    """Checked against the real pairing function on constructed copies."""
    from abicheck.compare.source_replay_twins import (
        REPLAY_TWINS,
        SOURCE_REPLAY_EVIDENCE,
        replay_twin_pairs,
    )
    from abicheck.model.change import Change

    edges = _chk.replay_twin_edges()
    for twin in REPLAY_TWINS:
        for header in twin.header:
            if header is twin.replay:
                continue
            h = Change(kind=header, symbol="n", description="h", old_value="n")
            r = Change(
                kind=twin.replay,
                symbol="n",
                description="r",
                old_value="n",
                evidence_category=SOURCE_REPLAY_EVIDENCE,
            )
            [(dropped, survivor)] = replay_twin_pairs([h, r], (twin,))
            assert (dropped.kind.value, survivor.kind.value) in edges
