#!/usr/bin/env python3
"""Explicit-state BFS over ChangeKindDecision.tla's transition relation.

An independent transcription of the spec's Init/Next (dedup -> policy ->
finish) that checks NoSilentLoss, SeverityPreserved, PolicyDoesNotChangeFacts,
ExitMonotone and ExitMatchesVerdict, in that order (the order of the cfg's
INVARIANTS line). Kinds, verdict ranks and dedup edges are parameters, so the
same relation can be instantiated from the real catalog (``catalog_edges``)
or from the six-kind subset MC_ChangeKindDecision.tla fixes for TLC.

    python3 formal/tla/check_changekind_decision.py                 # MC subset
    python3 formal/tla/check_changekind_decision.py --mutant weak   # must fail
    python3 formal/tla/check_changekind_decision.py --catalog-pairs # real edges

TLC on ChangeKindDecision_ok.cfg finds 159219 distinct states; this BFS must
find the same number for the MC subset (tests/test_changekind_decision_model.py).
"""

from __future__ import annotations

import argparse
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
    "SeverityPreserved",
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
}
MC_EDGES = frozenset(
    {
        ("struct_size_changed", "type_size_changed"),
        ("func_became_inline", "func_deleted"),
        ("var_value_changed", "constant_changed"),
    }
)
MC_WEAK_EDGES = MC_EDGES | {("constant_changed", "var_value_changed")}

# State: (phase, kind_of, facts, gone, survivor, disp, eff, exit); per-finding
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
]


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
    ) -> None:
        if mutant not in MUTANTS:
            raise ValueError(f"unknown mutant {mutant!r}")
        self.n = n_findings
        self.verdict_of = dict(verdict_of)
        self.edges = frozenset(edges)
        self.exit_of = exit_of
        self.mutant = mutant

    def initial_states(self) -> Iterator[State]:
        n = self.n
        for kinds in product(sorted(self.verdict_of), repeat=n):
            v = tuple(self.verdict_of[k] for k in kinds)
            yield ("dedup", kinds, v, frozenset(), (None,) * n, ("none",) * n, v, 0)

    def gate_verdict(self, s: State, values: tuple[int, ...]) -> int:
        _ph, _k, _f, gone, _s, disp, _e, _x = s
        gating = [
            i for i in range(self.n) if i not in gone and disp[i] != "acknowledged"
        ]
        return max((values[i] for i in gating), default=0)

    def successors(self, s: State) -> Iterator[State]:
        phase, kinds, facts, gone, surv, disp, eff, ex = s
        n = self.n
        if phase == "dedup":
            for f in range(n):
                for g in range(n):
                    if f == g or f in gone or g in gone:
                        continue
                    if (kinds[f], kinds[g]) not in self.edges:
                        continue
                    surv2 = (
                        surv if self.mutant == "unrecorded_dedup" else _set(surv, f, g)
                    )
                    yield (phase, kinds, facts, gone | {f}, surv2, disp, eff, ex)
            yield ("policy", kinds, facts, gone, surv, disp, eff, ex)
        elif phase == "policy":
            for f in range(n):
                if f in gone or disp[f] != "none":
                    continue
                disp2 = (
                    disp
                    if self.mutant == "silent_suppress"
                    else _set(disp, f, "suppressed")
                )
                yield (phase, kinds, facts, gone | {f}, surv, disp2, eff, ex)
                for r in RANKS:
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
                    )
                yield (
                    phase,
                    kinds,
                    facts,
                    gone,
                    surv,
                    _set(disp, f, "acknowledged"),
                    eff,
                    ex,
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
            )
        # phase == "done": only the stuttering step, which adds no state.

    def violated(self, s: State) -> str | None:
        phase, kinds, facts, gone, surv, disp, eff, ex = s
        n = self.n
        for f in gone:
            sv = surv[f]
            recorded = sv is not None and (kinds[f], kinds[sv]) in self.edges
            if disp[f] != "suppressed" and not recorded:
                return "NoSilentLoss"
        deduped = {f for f in gone if disp[f] != "suppressed"}
        truth = [self.verdict_of[kinds[i]] for i in range(n)]
        if max((truth[i] for i in range(n) if i not in deduped), default=0) != max(
            truth, default=0
        ):
            return "SeverityPreserved"
        if any(facts[i] != truth[i] for i in range(n)):
            return "PolicyDoesNotChangeFacts"
        if any(
            self.exit_of[a] > self.exit_of[b] for a in RANKS for b in RANKS if a <= b
        ):
            return "ExitMonotone"
        if phase == "done" and ex != self.exit_of[self.gate_verdict(s, eff)]:
            return "ExitMatchesVerdict"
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


def catalog_edges() -> tuple[dict[str, int], frozenset[tuple[str, str]]]:
    """Every (dropped, survivor) kind pair the real code can fold, with ranks.

    Reads the registry's declared ``subsumed_by``/``variant_of`` and the
    hand-written fold tables of ``compare/finding_dedup.py``. Imports abicheck,
    so it needs the package on ``sys.path``.
    """
    from abicheck.compare import finding_dedup as fd
    from abicheck.model.change_catalog.assembled import REGISTRY
    from abicheck.model.change_catalog.kinds import ChangeKind as K

    entries = REGISTRY.entries
    edges: set[tuple[str, str]] = set()
    for kind, meta in entries.items():
        for sub in meta.relations.subsumed_by:
            edges.add((kind, sub.kind))
    for dropped, survivor_kind in (
        (v, k) for k, v in fd._EXPORT_LOSS_ELF_ONLY_PARTNER.items()
    ):
        edges.add((dropped.value, survivor_kind.value))
    for d in fd._DELETION_CONSEQUENCE_KINDS:
        for p in fd._DELETION_PRIMARY_KINDS:
            edges.add((d.value, p.value))
    edges.add((K.VAR_VALUE_CHANGED.value, K.CONSTANT_CHANGED.value))
    edges.add((K.SYMBOL_VERSION_ALIAS_CHANGED.value, K.SYMBOL_MOVED_VERSION_NODE.value))
    by_cat: dict[str, list[str]] = {}
    for k, cat in fd.DEDUP_CATEGORY_BY_KIND.items():
        by_cat.setdefault(cat, []).append(k.value)
    for members in by_cat.values():
        edges.update((a, b) for a in members for b in members)  # any copy may win
    kinds = {k for e in edges for k in e}
    ranks = {k: VERDICT_RANK[str(entries[k].default_verdict.name)] for k in kinds}
    return ranks, frozenset(edges)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--findings", type=int, default=3)
    ap.add_argument("--mutant", default="none", choices=[*MUTANTS, "weak"])
    ap.add_argument(
        "--catalog-pairs",
        action="store_true",
        help="check each real catalog edge as its own two-kind instance",
    )
    a = ap.parse_args()
    mutant = "none" if a.mutant == "weak" else a.mutant
    if a.catalog_pairs:
        ranks, edges = catalog_edges()
        total, bad = 0, 0
        for d, s in sorted(edges):
            sub = {d: ranks[d], s: ranks[s]}
            n, inv, _ = Model(a.findings, sub, {(d, s)}, mutant=mutant).check()
            total += n
            if inv:
                bad += 1
                print(f"VIOLATED {inv}: {d} -> {s}")
        print(f"edges={len(edges)} states={total} violations={bad}")
        return
    edges = MC_WEAK_EDGES if a.mutant == "weak" else MC_EDGES
    n, inv, trace = Model(a.findings, MC_VERDICT, edges, mutant=mutant).check()
    print(f"states={n} mutant={a.mutant} findings={a.findings}")
    if inv is None:
        print("all invariants hold")
    else:
        print(f"{inv}: VIOLATED; trace:")
        for s in trace:
            print("  ", s)


if __name__ == "__main__":
    main()
