#!/usr/bin/env python3
"""Explicit-state BFS over ChangeKindDecision.tla's transition relation.

An independent transcription of the spec's Init/Next (dedup -> policy ->
finish) that checks NoSilentLoss, TwinVerdictEqual, SeverityPreserved,
EvidenceMonotone, PolicyDoesNotChangeFacts, ExitMonotone and
ExitMatchesVerdict, in that order (the order of the cfgs' INVARIANTS line; a
Model may check a subset, as ChangeKindDecision_lower.cfg does). Kinds, verdict ranks and dedup edges are parameters, so the
same relation can be instantiated from the real catalog (``catalog_edges``)
or from the seven-kind subset MC_ChangeKindDecision.tla fixes for TLC.

    python3 formal/tla/check_changekind_decision.py                 # MC subset
    python3 formal/tla/check_changekind_decision.py --mutant weak   # must fail
    python3 formal/tla/check_changekind_decision.py --mutant escalate
    python3 formal/tla/check_changekind_decision.py --catalog-pairs # real edges

TLC on ChangeKindDecision_ok.cfg finds 1056212 distinct states; this BFS must
find the same number for the MC subset (tests/test_changekind_decision_model.py).
"""

from __future__ import annotations

import argparse
import sys
from collections import deque
from collections.abc import Iterable, Iterator, Mapping
from itertools import product

RANKS = range(5)  # NO_CHANGE, COMPATIBLE, COMPATIBLE_WITH_RISK, API_BREAK, BREAKING
VERDICT_RANK = {
    "NO_CHANGE": 0,
    "COMPATIBLE": 1,
    "COMPATIBLE_WITH_RISK": 2,
    "API_BREAK": 3,
    "BREAKING": 4,
}
#: severity.legacy_exit_code, by rank.
LEGACY_EXIT = (0, 0, 0, 2, 4)
MUTANTS = (
    "none",
    "unrecorded_dedup",
    "silent_suppress",
    "policy_rewrites_fact",
    "exit_from_facts",
)
INVARIANTS = (
    "NoSilentLoss",
    "TwinVerdictEqual",
    "SeverityPreserved",
    "EvidenceMonotone",
    "PolicyDoesNotChangeFacts",
    "ExitMonotone",
    "ExitMatchesVerdict",
)

#: MC_ChangeKindDecision.tla's constants, spelled again here.
MC_VERDICT = {
    "struct_size_changed": 4,
    "type_size_changed": 4,
    "func_became_inline": 2,
    "func_deleted": 4,
    "var_value_changed": 1,
    "constant_changed": 3,
    "constexpr_value_changed": 3,
}
MC_EDGES = frozenset(
    {
        ("struct_size_changed", "type_size_changed"),
        ("func_became_inline", "func_deleted"),
        ("var_value_changed", "constant_changed"),
        ("constexpr_value_changed", "constant_changed"),
    }
)
MC_WEAK_EDGES = MC_EDGES | {("constant_changed", "var_value_changed")}
#: Evidence tier per kind: 0 binary, 1 header, 2 source replay.
TIER_BINARY, TIER_HEADER, TIER_REPLAY = 0, 1, 2
MC_TIER = {
    k: TIER_REPLAY if k == "constexpr_value_changed" else TIER_HEADER
    for k in MC_VERDICT
}
MC_TWINS = frozenset(
    {
        ("constexpr_value_changed", "constant_changed"),
        ("constant_changed", "constexpr_value_changed"),
    }
)
#: Seeded twin defects: the replay copy rated BREAKING; the escalating variant
#: keeps it (stronger survivor), the lowering variant keeps the header copy.
MC_ESC_VERDICT = {**MC_VERDICT, "constexpr_value_changed": 4}
MC_ESC_EDGES = (MC_EDGES - {("constexpr_value_changed", "constant_changed")}) | {
    ("constant_changed", "constexpr_value_changed")
}
MC_LOW_EDGES = MC_EDGES
#: ChangeKindDecision_lower.cfg's INVARIANTS line (EvidenceMonotone left out).
LOWER_INVARIANTS = tuple(i for i in INVARIANTS if i != "EvidenceMonotone")

# State: (phase, kind_of, facts, gone, survivor, disp, eff, exit, mode); per-finding
# tuples are indexed by finding 0..n-1, survivor entries are an index or None.
State = tuple[
    str,
    tuple[str, ...],
    tuple[int, ...],
    frozenset[int],
    tuple[int | None, ...],
    tuple[str, ...],
    tuple[int, ...],
    int,
    str,
]

#: The acknowledgment policy, fixed per run (``breaks: accept`` or not).
MODES = ("default", "accept")
#: ``breaks: accept`` lifts only an acknowledged API_BREAK or BREAKING.
ACCEPTABLE_RANKS = frozenset({3, 4})


def _set(t: tuple, i: int, v: object) -> tuple:
    return t[:i] + (v,) + t[i + 1 :]


class Model:
    def __init__(
        self,
        n_findings: int,
        verdict_of: Mapping[str, int],
        edges: Iterable[tuple[str, str]],
        exit_of: tuple[int, ...] = LEGACY_EXIT,
        mutant: str = "none",
        *,
        tier_of: Mapping[str, int] | None = None,
        twins: Iterable[tuple[str, str]] = (),
        replay_pairs: Iterable[tuple[str, str]] | None = None,
        replay_kinds: Iterable[str] | None = None,
        invariants: tuple[str, ...] = INVARIANTS,
    ) -> None:
        if mutant not in MUTANTS:
            raise ValueError(f"unknown mutant {mutant!r}")
        self.n = n_findings
        self.verdict_of = dict(verdict_of)
        self.edges = frozenset(edges)
        self.exit_of = exit_of
        self.mutant = mutant
        self.tier_of = dict(tier_of) if tier_of else dict.fromkeys(self.verdict_of, 1)
        self.twins = frozenset(twins)
        # REPLAY_TWINS pairs, which the runtime pairs one for one. Defaults to
        # the cross-tier twins, as in the hand-written MC models.
        self.replay_pairs = (
            frozenset(replay_pairs)
            if replay_pairs is not None
            else frozenset(
                (a, b) for a, b in self.twins if self.tier_of[a] != self.tier_of[b]
            )
        )
        # A replay pair need not be in twins: RESTATEMENTS take a pair out of
        # twins (verdict equality) but not out of one-for-one pairing.
        # The replay kind heading each REPLAY_TWINS row; by default the
        # highest-tier member of each replay pair, as in the MC fixtures.
        self.replay_kinds = (
            frozenset(replay_kinds)
            if replay_kinds is not None
            else frozenset(
                a for a, b in self.replay_pairs if self.tier_of[a] > self.tier_of[b]
            )
        )
        if not self.replay_pairs <= self.twins | self.edges | {
            (b, a) for a, b in self.edges
        }:
            raise ValueError("replay_pairs must be twins or fold edges")
        unknown = set(invariants) - set(INVARIANTS)
        if unknown:
            raise ValueError(f"unknown invariants {sorted(unknown)}")
        self.invariants = tuple(i for i in INVARIANTS if i in invariants)

    def _replay_pair(self, a: str, b: str) -> bool:
        """A REPLAY_TWINS pair: the runtime pairs it one for one."""
        return (a, b) in self.replay_pairs

    def fact_of(self, k: str) -> set[str]:
        return {k} | {j for j in self.verdict_of if (k, j) in self.twins}

    def initial_states(self) -> Iterator[State]:
        n = self.n
        for kinds in product(sorted(self.verdict_of), repeat=n):
            v = tuple(self.verdict_of[k] for k in kinds)
            for mode in MODES:
                yield (
                    "dedup",
                    kinds,
                    v,
                    frozenset(),
                    (None,) * n,
                    ("none",) * n,
                    v,
                    0,
                    mode,
                )

    def gate_verdict(self, s: State, values: tuple[int, ...]) -> int:
        _ph, _k, _f, gone, _s, disp, _e, _x, _m = s
        gating = [i for i in range(self.n) if i not in gone and disp[i] != "accepted"]
        return max((values[i] for i in gating), default=0)

    def successors(self, s: State) -> Iterator[State]:
        phase, kinds, facts, gone, surv, disp, eff, ex, mode = s
        n = self.n
        if phase == "dedup":
            for f in range(n):
                for g in range(n):
                    if f == g or f in gone or g in gone:
                        continue
                    if (kinds[f], kinds[g]) not in self.edges:
                        continue
                    if self._replay_pair(kinds[f], kinds[g]) and any(
                        surv[h] == g
                        and self._replay_pair(kinds[h], kinds[g])
                        and (kinds[h] == kinds[f] or kinds[g] in self.replay_kinds)
                        for h in gone
                    ):
                        continue  # one REPLAY_TWINS row pairs one for one
                    surv2 = (
                        surv if self.mutant == "unrecorded_dedup" else _set(surv, f, g)
                    )
                    yield (phase, kinds, facts, gone | {f}, surv2, disp, eff, ex, mode)
            yield ("policy", kinds, facts, gone, surv, disp, eff, ex, mode)
        elif phase == "policy":
            for f in range(n):
                if f in gone or disp[f] not in ("none", "reclassified"):
                    continue
                # Acknowledgments run after reclassification, which leaves the
                # record gating: a reclassified finding can still be
                # acknowledged or accepted at its effective verdict.
                eligible = mode == "accept" and eff[f] in ACCEPTABLE_RANKS
                for mark in ("accepted",) if eligible else ("acknowledged",):
                    yield (
                        phase,
                        kinds,
                        facts,
                        gone,
                        surv,
                        _set(disp, f, mark),
                        eff,
                        ex,
                        mode,
                    )
                if disp[f] != "none":
                    continue
                disp2 = (
                    disp
                    if self.mutant == "silent_suppress"
                    else _set(disp, f, "suppressed")
                )
                yield (phase, kinds, facts, gone | {f}, surv, disp2, eff, ex, mode)
                for r in RANKS[1:]:  # a ReclassifyRule never targets NO_CHANGE
                    if r == facts[f]:
                        continue
                    facts2 = (
                        _set(facts, f, r)
                        if self.mutant == "policy_rewrites_fact"
                        else facts
                    )
                    yield (
                        phase,
                        kinds,
                        facts2,
                        gone,
                        surv,
                        _set(disp, f, "reclassified"),
                        _set(eff, f, r),
                        ex,
                        mode,
                    )
            src = facts if self.mutant == "exit_from_facts" else eff
            yield (
                "done",
                kinds,
                facts,
                gone,
                surv,
                disp,
                eff,
                self.exit_of[self.gate_verdict(s, src)],
                mode,
            )
        # phase == "done": only the stuttering step, which adds no state.

    def _holds(self, name: str, s: State) -> bool:  # noqa: PLR0911
        phase, kinds, facts, gone, surv, disp, eff, ex, _mode = s
        n = self.n
        deduped = {f for f in gone if disp[f] != "suppressed"}
        truth = [self.verdict_of[kinds[i]] for i in range(n)]
        if name == "NoSilentLoss":
            for f in gone:
                sv = surv[f]
                recorded = sv is not None and (kinds[f], kinds[sv]) in self.edges
                if disp[f] != "suppressed" and not recorded:
                    return False
            return True
        if name == "TwinVerdictEqual":
            return all(
                truth[f] == truth[surv[f]]
                for f in deduped
                if surv[f] is not None and (kinds[f], kinds[surv[f]]) in self.twins
            )
        if name == "SeverityPreserved":
            kept = (truth[i] for i in range(n) if i not in deduped)
            return max(kept, default=0) == max(truth, default=0)
        if name == "EvidenceMonotone":
            for f in range(n):
                if f in deduped:
                    continue
                fact = self.fact_of(kinds[f])
                obs = [g for g in range(n) if kinds[g] in fact]
                low = min(self.tier_of[kinds[g]] for g in obs)
                base = max(truth[g] for g in obs if self.tier_of[kinds[g]] == low)
                seen = max((truth[g] for g in obs if g not in deduped), default=0)
                if seen != base:
                    return False
            return True
        if name == "PolicyDoesNotChangeFacts":
            return all(facts[i] == truth[i] for i in range(n))
        if name == "ExitMonotone":
            return all(
                self.exit_of[a] <= self.exit_of[b]
                for a in RANKS
                for b in RANKS
                if a <= b
            )
        assert name == "ExitMatchesVerdict"
        return phase != "done" or ex == self.exit_of[self.gate_verdict(s, eff)]

    def violated(self, s: State) -> str | None:
        for name in self.invariants:
            if not self._holds(name, s):
                return name
        return None

    def check(self) -> tuple[int, str | None, list[State]]:
        """BFS; returns (distinct states, violated invariant or None, trace)."""
        parent: dict[State, State | None] = {}
        queue: deque[State] = deque()
        for s in self.initial_states():
            if s not in parent:
                parent[s] = None
                queue.append(s)
        while queue:
            s = queue.popleft()
            bad = self.violated(s)
            if bad is not None:
                trace: list[State] = []
                cur: State | None = s
                while cur is not None:
                    trace.append(cur)
                    cur = parent[cur]
                return len(parent), bad, trace[::-1]
            for nxt in self.successors(s):
                if nxt not in parent:
                    parent[nxt] = s
                    queue.append(nxt)
        return len(parent), None, []


#: Every module-level table in ``compare/``/``policy/`` that folds, pairs or
#: identifies findings across kinds, and how this module reads it. A table
#: missing here fails ``tests/test_changekind_decision_catalog.py`` (it scans
#: the source for such tables), so a new same-fact table cannot bypass the model.
FOLD_TABLES: dict[str, str] = {
    "abicheck.compare.finding_dedup._EXPORT_LOSS_ELF_ONLY_PARTNER": "same_fact",
    "abicheck.compare.finding_dedup._DELETION_CONSEQUENCE_KINDS": "consequence",
    "abicheck.compare.finding_dedup._DELETION_PRIMARY_KINDS": "consequence",
    "abicheck.compare.finding_dedup.DEDUP_CATEGORY_BY_KIND": "same_fact",
    "abicheck.compare.finding_dedup._ENUM_DEDUP_KINDS": "same_kind",
    "abicheck.compare.finding_dedup._SUBSUMED_AST_KINDS": "same_fact",
    "abicheck.compare.finding_dedup._DEDUP_PREFERENCE": "survivor_order",
    "abicheck.compare.record_tier_twins.RECORD_TWIN_KINDS": "same_kind",
    "abicheck.compare.source_replay_twins.REPLAY_TWINS": "same_fact",
    "abicheck.compare.source_replay_twins.DISTINCT_FACETS": "not_folded",
    "abicheck.compare.source_replay_twins.REPLAY_ONLY": "not_folded",
    "abicheck.compare.finding_identity.change_kinds._EQUIVALENT_CHANGE_CATEGORIES": "same_fact",
    # Derived findings move to the redundant bucket with caused_by_type; they
    # stay visible, so no fold edge (and no verdict equality) is implied.
    "abicheck.compare.finding_redundancy.ROOT_TYPE_CHANGE_KINDS": "not_folded",
    "abicheck.compare.finding_redundancy._DERIVED_CHANGE_KINDS": "not_folded",
    "abicheck.compare.finding_redundancy.ALWAYS_INDEPENDENT_KINDS": "not_folded",
    # Annotation only: a description clause names the root; nothing is dropped.
    "abicheck.compare.target_isa._CONSEQUENCE_KINDS": "not_folded",
    "abicheck.policy.contract_dependency_origin._RECORD_DERIVED_KINDS": "not_folded",
}
#: Folds written inline in finding_dedup.py rather than as a table.
INLINE_FOLDS: dict[str, tuple[str, str]] = {
    "_drop_constant_value_restatements": ("var_value_changed", "constant_changed"),
    "alias-change / node-move fold": (
        "symbol_version_alias_changed",
        "symbol_moved_version_node",
    ),
}
REPLAY_EVIDENCE_TIER = TIER_REPLAY


def _rank(entries: Mapping[str, object], kind: str) -> int:
    return VERDICT_RANK[str(entries[kind].default_verdict.name)]  # type: ignore[attr-defined]


def replay_twin_edges() -> dict[tuple[str, str], str]:
    """``{(dropped, survivor): owner}`` for every REPLAY_TWINS pair, oriented as
    ``source_replay_twins._pair_one_twin`` orients it at run time: the replay
    copy survives when ``owner == "replay"`` or its default verdict is strictly
    more severe; otherwise the header copy survives."""
    from abicheck.compare.source_replay_twins import REPLAY_TWINS
    from abicheck.model.change_catalog.assembled import REGISTRY

    e = REGISTRY.entries
    edges: dict[tuple[str, str], str] = {}
    for twin in REPLAY_TWINS:
        r = twin.replay.value
        for header in twin.header:
            h = header.value
            if twin.owner == "replay" or _rank(e, r) > _rank(e, h):
                edges[(h, r)] = twin.owner
            else:
                edges[(r, h)] = twin.owner
    return edges


def catalog_twins() -> dict[tuple[str, str], str]:
    """``{(a, b): source}`` for every pair of kinds the code treats as ONE fact
    (same observation at another tier or by another detector), both orders."""
    from abicheck.compare import finding_dedup as fd
    from abicheck.compare.finding_identity import change_kinds as ck
    from abicheck.compare.source_replay_twins import REPLAY_TWINS
    from abicheck.model.change_catalog.assembled import REGISTRY

    pairs: dict[tuple[str, str], str] = {}

    def add(a: str, b: str, src: str) -> None:
        if a != b:
            pairs.setdefault((a, b), src)
            pairs.setdefault((b, a), src)

    for kind, meta in REGISTRY.entries.items():
        rel = meta.relations
        for sub in rel.subsumed_by:
            add(kind, sub.kind, "registry subsumed_by")
        if rel.variant_of is not None:
            add(kind, str(rel.variant_of), "registry variant_of")
        if rel.same_event_as is not None:
            add(kind, str(rel.same_event_as), "registry same_event_as")
    for twin in REPLAY_TWINS:
        for header in twin.header:
            add(twin.replay.value, header.value, "REPLAY_TWINS")
    for survivor, dropped in fd._EXPORT_LOSS_ELF_ONLY_PARTNER.items():
        add(dropped.value, survivor.value, "_EXPORT_LOSS_ELF_ONLY_PARTNER")
    for src, (a, b) in INLINE_FOLDS.items():
        add(a, b, src)
    for table, name in (
        (
            {k.value: c for k, c in fd.DEDUP_CATEGORY_BY_KIND.items()},
            "DEDUP_CATEGORY_BY_KIND",
        ),
        (ck._EQUIVALENT_CHANGE_CATEGORIES, "_EQUIVALENT_CHANGE_CATEGORIES"),
    ):
        by_cat: dict[str, list[str]] = {}
        for k, cat in table.items():
            by_cat.setdefault(cat, []).append(k)
        for members in by_cat.values():
            for a in members:
                for b in members:
                    add(a, b, name)
    return pairs


def catalog_tiers(kinds: Iterable[str]) -> dict[str, int]:
    """Evidence tier per kind: replay kinds of REPLAY_TWINS are tier 2 (a kind
    both tiers emit, e.g. inline_function_removed, is read as header), ELF-only
    kinds tier 0, every other kind tier 1. An approximation: the model ties the
    tier to the kind, the code to the finding's ``evidence_category``."""
    from abicheck.compare.source_replay_twins import REPLAY_TWINS

    header_kinds = {h.value for t in REPLAY_TWINS for h in t.header}
    replay = {t.replay.value for t in REPLAY_TWINS} - header_kinds
    return {
        k: TIER_REPLAY
        if k in replay
        else TIER_BINARY
        if k.endswith("_elf_only")
        else TIER_HEADER
        for k in kinds
    }


def catalog_edges() -> tuple[dict[str, int], frozenset[tuple[str, str]]]:
    """The kind-pair folds of the modeled families, with ranks.

    Covers declared subsumption, the cross-kind fold tables and replay twins;
    the separate ``DeduplicateAstDwarf`` exact-copy dedup (same finding seen
    twice) is not a kind-pair fold and is out of scope here.

    Reads the registry's declared ``subsumed_by``, the hand-written fold
    tables of ``compare/finding_dedup.py`` and ``REPLAY_TWINS`` (oriented by
    the run-time survivor rule). Imports abicheck, so it needs the package on
    ``sys.path``.
    """
    from abicheck.compare import finding_dedup as fd
    from abicheck.model.change_catalog.assembled import REGISTRY

    entries = REGISTRY.entries
    edges: set[tuple[str, str]] = set()
    for kind, meta in entries.items():
        for sub in meta.relations.subsumed_by:
            edges.add((kind, sub.kind))
    for survivor_kind, dropped in fd._EXPORT_LOSS_ELF_ONLY_PARTNER.items():
        edges.add((dropped.value, survivor_kind.value))
    for d in fd._DELETION_CONSEQUENCE_KINDS:
        for p in fd._DELETION_PRIMARY_KINDS:
            edges.add((d.value, p.value))
    edges.update(INLINE_FOLDS.values())
    edges.update(replay_twin_edges())
    by_cat: dict[str, list[str]] = {}
    for k, cat in fd.DEDUP_CATEGORY_BY_KIND.items():
        by_cat.setdefault(cat, []).append(k.value)
    for members in by_cat.values():
        edges.update((a, b) for a in members for b in members)  # any copy may win
    kinds = {k for e in edges for k in e}
    ranks = {k: _rank(entries, k) for k in kinds}
    return ranks, frozenset(edges)


#: Same-fact folds whose two kinds legitimately carry different verdicts: the
#: dropped kind is a coarser reading of the fact the survivor states exactly
#: (an opaque replay reading, a value seen without its constness, a symbol
#: seen without its declaration), and the fold keeps the stricter survivor.
#: TwinVerdictEqual does not apply to them; SeverityPreserved still does, and
#: ``tests/test_changekind_decision_model.py`` asserts each survivor is
#: strictly stricter. A new unequal twin is either a fix or a reasoned entry.
RESTATEMENTS: dict[tuple[str, str], str] = {
    ("concept_constraint_changed", "concept_tightened"): (
        "replay's opaque constraint edit, refined by the header tier's proof "
        "that the constraint tightened"
    ),
    ("public_typedef_target_changed", "typedef_base_changed"): (
        "the public-surface reading of a typedef retarget, stated with its "
        "layout consequence"
    ),
    ("public_macro_expansion_changed", "public_macro_removed"): (
        "replay's sight of a macro whose name is a declaration now, refined by "
        "the header tier's proof that the declaration does not take the old call"
    ),
    ("public_macro_expansion_changed", "public_macro_value_changed"): (
        "the same sight, refined by the header tier's value of the declaration"
    ),
    ("symbol_version_alias_changed", "symbol_moved_version_node"): (
        "an alias edit that, with the old node gone, is the move itself"
    ),
    ("var_value_changed", "constant_changed"): (
        "a variable's value, stated as a constant once its constness is known"
    ),
    **{
        (replay, binary): (
            "replay's mapping reading of a symbol the binary tier reports as "
            "removed or hidden"
        )
        for replay in (
            "source_decl_binary_symbol_mismatch",
            "source_to_binary_mapping_changed",
        )
        for binary in (
            "func_deleted",
            "func_deleted_dwarf",
            "func_removed",
            "func_visibility_changed",
            "var_removed",
            "var_visibility_changed",
        )
    },
}


def catalog_pair_model(d: str, s: str, n: int = 3) -> Model:
    """The model of one real fold edge, with its twin relation, replay pairs
    and tiers as the catalog declares them."""
    ranks, _ = catalog_edges()
    twins = {p for p in catalog_twins() if p not in RESTATEMENTS}
    sub = {d: ranks[d], s: ranks[s]}
    tw = {p for p in twins if set(p) <= set(sub)}
    replay = {q for e in replay_twin_edges() for q in (e, e[::-1])}
    pair = {(d, s), (s, d)}
    return Model(
        n,
        sub,
        {(d, s)},
        tier_of=catalog_tiers(sub),
        twins=tw,
        replay_pairs=pair & replay,
    )


def check_catalog_pair(d: str, s: str, n: int = 3) -> str | None:
    """The model on one real fold edge: the first violated invariant, if any."""
    _n, inv, _ = catalog_pair_model(d, s, n).check()
    return inv


def mc_model(name: str = "none", n_findings: int = 3) -> Model:
    """The Model a ChangeKindDecision_<cfg>.cfg instantiates (``ok`` is "none")."""
    verdict, edges, invs = MC_VERDICT, MC_EDGES, INVARIANTS
    mutant = name
    if name == "weak":
        edges, mutant = MC_WEAK_EDGES, "none"
    elif name == "escalate":
        verdict, edges, mutant = MC_ESC_VERDICT, MC_ESC_EDGES, "none"
    elif name == "lower":
        verdict, edges, mutant, invs = (
            MC_ESC_VERDICT,
            MC_LOW_EDGES,
            "none",
            LOWER_INVARIANTS,
        )
    return Model(
        n_findings,
        verdict,
        edges,
        mutant=mutant,
        tier_of=MC_TIER,
        twins=MC_TWINS,
        invariants=invs,
    )


def main() -> int:
    """Exit 0 when every invariant holds, 1 on a violation."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--findings", type=int, default=3)
    ap.add_argument(
        "--mutant", default="none", choices=[*MUTANTS, "weak", "escalate", "lower"]
    )
    ap.add_argument(
        "--catalog-pairs",
        action="store_true",
        help="check each real catalog edge as its own two-kind instance",
    )
    a = ap.parse_args()
    if a.catalog_pairs:
        _ranks, edges = catalog_edges()
        bad = 0
        for d, s in sorted(edges):
            inv = check_catalog_pair(d, s, a.findings)
            if inv:
                bad += 1
                print(f"VIOLATED {inv}: {d} -> {s}")
        print(f"edges={len(edges)} violations={bad}")
        return 1 if bad else 0
    n, inv, trace = mc_model(a.mutant, a.findings).check()
    print(f"states={n} mutant={a.mutant} findings={a.findings}")
    if inv is None:
        print("all invariants hold")
        return 0
    print(f"{inv}: VIOLATED; trace:")
    for s in trace:
        print("  ", s)
    return 1


if __name__ == "__main__":
    sys.exit(main())
