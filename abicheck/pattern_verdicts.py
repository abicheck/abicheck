# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Pattern-aware verdict modulation (ADR-027 A4 / D4).

A post-processing pass that runs after detectors produce :class:`Change`
objects and before policy classification — the structural twin of ADR-024's
``FilterNonPublicSurface``. It uses the idiom/anti-pattern evidence from
:mod:`abicheck.idioms` (recomputed from both snapshots' declaration graphs) to:

- **demote** a layout change on a provably-opaque or PIMPL-hidden type to
  compatible (reason ``opaque-by-construction`` / ``pimpl-impl-hidden``), and
- **raise** a finding when an opacity/handle guarantee is *lost*: a risk for
  a type whose layout became visible (``OPAQUE_INVARIANT_BROKEN``), a break for
  a handle of another type (``HANDLE_TYPE_CHANGED``), and
- **annotate** findings sitting on a recognised ABI anti-pattern surface.

The governing contract is inherited verbatim from ADR-024: a modulation may
**demote with a disclosed reason** or **raise** a finding; it may **never
silently delete** one. Every modulation is recorded in the returned ledger,
attributed to the rule that made it, and reversed by ``--no-pattern-verdicts``.

Anti-hiding guards:

- Demotion is gated to the ``HEADER_AWARE`` evidence tier — the idiom evidence
  needs the AST (D4.1 "confidence floor by tier").
- A demotion requires the idiom to hold on **both** snapshots; if opaqueness
  was lost, the opaque demote does not fire and an ``OPAQUE_INVARIANT_BROKEN``
  finding is emitted instead (never a silent demotion).
- A ``frozen_namespace_violation`` finding is never demoted.
- The PIMPL demote fires only when the wrapper's *own* layout is byte-identical
  across both snapshots and only the hidden pointee changed.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .compare.callable_alias_targets import equivalent_callable_aliases
from .compare.dependency_presence import DependencyPresence
from .compare.nameless_types import AliasOwnedTags, alias_target_changes
from .compare.same_type_slots import same_alias_target
from .compare.source_only_retarget import retargets_a_handle
from .idioms import (
    AntiPattern,
    Idiom,
    IdiomTag,
    detect_antipatterns,
    recognise_idioms,
)
from .model import AbiSnapshot
from .model.change import Change
from .model.change_catalog.kinds import ChangeKind
from .model.declarator_qualifiers import canonicalize_literal_exception_suffix
from .model.evidence_status import EvidenceTier, ReachabilityState
from .model.source_name_table import TEMPLATE_ALIAS, family_rows
from .policy.classification import Verdict
from .policy.public_use_index import (
    PublicUseIndex,
    build_public_use_index,
    query_public_use,
)
from .surface_graph import SurfaceGraph, build_surface_graph

if TYPE_CHECKING:
    from .model.identity import EntityId

logger = logging.getLogger(__name__)

# Layout-shaped findings the opaque/PIMPL demote rules may act on.
_LAYOUT_KINDS = frozenset(
    {
        ChangeKind.TYPE_SIZE_CHANGED,
        ChangeKind.TYPE_ALIGNMENT_CHANGED,
        ChangeKind.TYPE_FIELD_REMOVED,
        ChangeKind.TYPE_FIELD_ADDED,
        ChangeKind.TYPE_FIELD_OFFSET_CHANGED,
        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
        ChangeKind.TYPE_FIELD_ADDED_COMPATIBLE,
        ChangeKind.FIELD_BITFIELD_CHANGED,
    }
)


@dataclass
class PatternModulation:
    """One disclosed pattern-aware modulation (ADR-027 D4.3 ledger row)."""

    symbol: str
    original_category: str
    new_category: str
    rule_id: str
    reason: str
    evidence_tier: str
    edges_matched: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "symbol": self.symbol,
            "original_category": self.original_category,
            "new_category": self.new_category,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "evidence_tier": self.evidence_tier,
            "edges_matched": list(self.edges_matched),
        }


class _TypeNameIndex:
    """One snapshot's type names, indexed once per comparison.

    Name resolution used to rebuild the name set and rescan it for every
    finding (``_type_names`` + a linear short-name scan), so a run with many
    layout findings over many types was quadratic in the type count. The
    index answers the same questions in O(1): exact membership, the unique
    short-name owner, and how many types share a short name.
    """

    __slots__ = ("names", "by_short", "first_record")

    def __init__(self, snap: AbiSnapshot) -> None:
        self.names: frozenset[str] = frozenset(
            rec.name for rec in snap.declarations.types
        )
        self.by_short: dict[str, list[str]] = {}
        for n in self.names:
            self.by_short.setdefault(n.rsplit("::", 1)[-1], []).append(n)
        # First record per exact name, matching ``next(...)``'s first-match
        # semantics over the declaration order.
        self.first_record: dict[str, object] = {}
        for rec in snap.declarations.types:
            self.first_record.setdefault(rec.name, rec)

    def resolve(self, name: str) -> str | None:
        """Resolve *name* to a single key, requiring an *unambiguous* match.

        Exact (fully-qualified) match always wins. Otherwise fall back to matching
        on the unqualified short name **only when exactly one key carries it** —
        so two public types that share a short name across different namespaces
        (e.g. ``ns1::Ctx`` and ``ns2::Ctx``) never borrow each other's idiom
        evidence. An ambiguous short name returns ``None`` (no match), which keeps
        a pattern demotion from firing on the wrong type (ADR-027 review).
        """
        if name in self.names:
            return name
        candidates = self.by_short.get(name.rsplit("::", 1)[-1], [])
        if len(candidates) == 1:
            return candidates[0]
        return None

    def short_name_count(self, short: str) -> int:
        return len(self.by_short.get(short, ()))


def _is_alias_template(alias: str, snapshot: AbiSnapshot) -> bool:
    """Whether every alias of the bare name *alias* is an alias template."""
    leaf = alias.rpartition("::")[2]
    named = {
        name
        for name in snapshot.declarations.typedefs_qualified
        if name == alias or name.rpartition("::")[2] == leaf
    }
    templates = family_rows(snapshot.cxx_source_names or {}, TEMPLATE_ALIAS)
    return bool(named) and named <= templates.keys()


def _tags_for(
    idioms: dict[str, list[IdiomTag]], name: str, type_names: _TypeNameIndex
) -> list[IdiomTag]:
    # Ambiguity is judged against the *whole* type universe, not just the
    # idiom-tagged subset: if two public types share a short name, an
    # unqualified reference is ambiguous and must not resolve to either (even if
    # only one happens to carry an idiom tag) — ADR-027 review.
    key = type_names.resolve(name)
    return idioms.get(key, []) if key is not None else []


def _has_idiom(
    idioms: dict[str, list[IdiomTag]],
    name: str,
    idiom: Idiom,
    type_names: _TypeNameIndex,
) -> IdiomTag | None:
    for t in _tags_for(idioms, name, type_names):
        if t.idiom == idiom:
            return t
    return None


def _verdict_label(v: Verdict) -> str:
    return v.value.lower()


def _exact_record(names: _TypeNameIndex, name: str) -> object | None:
    """Return the type record whose name matches *name* exactly, else None.

    The lost-invariant transition (D2.2) must use the **same** qualified type
    identity across snapshots — never a short-name fallback. Otherwise a removed
    or renamed old type (e.g. ``ns1::Ctx``) could resolve to an unrelated new
    type sharing its short name (``ns2::Ctx``) and wrongly raise
    ``OPAQUE_INVARIANT_BROKEN`` instead of letting the normal removed/renamed
    handling cover it (ADR-027 review).
    """
    return names.first_record.get(name)


def apply_pattern_verdicts(
    changes: list[Change],
    old: AbiSnapshot,
    new: AbiSnapshot,
    *,
    evidence_tier: EvidenceTier,
    protected_kinds: frozenset[ChangeKind] = frozenset(),
    old_public_entity_ids: frozenset[EntityId] | None = None,
    new_public_entity_ids: frozenset[EntityId] | None = None,
) -> list[dict[str, object]]:
    """Modulate *changes* in place using idiom evidence; return the ledger.

    Demotions set ``Change.effective_verdict`` / ``modulation_reason`` /
    ``modulation_rule`` on the existing finding (re-categorised in place, never
    dropped). Lost-invariant transitions are appended to *changes* as new
    ``OPAQUE_INVARIANT_BROKEN`` / ``HANDLE_TYPE_CHANGED`` findings. The returned
    list is the JSON/SARIF ``pattern_modulations`` ledger.

    *protected_kinds* are kinds the user has explicitly reclassified via a
    policy file. A pattern demotion never fires on such a kind: an explicit
    user override is authoritative and must win over an automated heuristic in
    **both** the aggregate verdict and per-finding classification (ADR-027
    review). Raises and annotations still apply — they never hide a finding.

    *old_public_entity_ids*/*new_public_entity_ids* (ADR-063 Phase 3 D5):
    each side's own already-resolved ``policy.public_surface_index.
    PublicSurfaceQuery`` answer, threaded to its *matching*
    ``build_surface_graph()`` call below — never the other side's set,
    since old and new can genuinely have different public reachability (a
    declaration crossing the public/private line is exactly the kind of
    change this whole pipeline exists to detect). ``None`` (every call
    site outside ``compare()``'s own pipeline) preserves the exact
    pre-Phase-3 ``Visibility.PUBLIC``-derived behavior on that side.
    """
    old_graph = build_surface_graph(old, public_entity_ids=old_public_entity_ids)
    new_graph = build_surface_graph(new, public_entity_ids=new_public_entity_ids)
    old_idioms = recognise_idioms(old_graph)
    new_idioms = recognise_idioms(new_graph)
    old_aps = detect_antipatterns(old_graph)
    new_aps = detect_antipatterns(new_graph)
    tier = (
        evidence_tier.value if isinstance(evidence_tier, EvidenceTier) else "elf_only"
    )
    demote_allowed = (
        isinstance(evidence_tier, EvidenceTier)
        and evidence_tier.rank >= EvidenceTier.HEADER_AWARE.rank
    )

    ledger: list[PatternModulation] = []
    old_names = _TypeNameIndex(old)
    new_names = _TypeNameIndex(new)
    pimpl_index = _PimplPointeeIndex(old_idioms)

    # 1. Lost-invariant transitions (raises) — emitted before demotion so a type
    #    that *lost* opaqueness is never both demoted and flagged.
    transitions = _emit_lost_invariants(
        changes, old, new, new_graph, old_idioms, tier, new_names
    )
    changes.extend(t for t, _ in transitions)
    ledger.extend(m for _, m in transitions)

    # 2. Newly-introduced anti-patterns (old clean → new dirty), as RISK findings
    #    — pre-existing debt is not nagged about on every run (D2.2).
    new_ap_transitions = _emit_new_antipatterns(changes, old_aps, new_aps, tier)
    changes.extend(t for t, _ in new_ap_transitions)
    ledger.extend(m for _, m in new_ap_transitions)

    # 3. Per-finding modulation of existing changes.
    ap_index = _AntiPatternIndex(new_aps)
    for c in changes:
        m = _modulate_change(
            c,
            old_idioms,
            new_idioms,
            ap_index,
            tier,
            demote_allowed,
            old_names,
            new_names,
            pimpl_index,
            protected_kinds,
        )
        if m is not None:
            ledger.append(m)

    return [m.to_dict() for m in ledger]


def _emit_new_antipatterns(
    changes: list[Change],
    old_aps: list[AntiPattern],
    new_aps: list[AntiPattern],
    tier: str,
) -> list[tuple[Change, PatternModulation]]:
    """Emit RISK findings for anti-patterns present in new but not old."""
    old_keys = {(a.kind, a.symbol) for a in old_aps}
    existing = {(c.kind, c.symbol) for c in changes}
    out: list[tuple[Change, PatternModulation]] = []
    for ap in new_aps:
        key = (ap.kind, ap.symbol)
        if key in old_keys or key in existing:
            continue
        existing.add(key)
        change = Change(
            kind=ap.kind,
            symbol=ap.symbol,
            description=ap.description,
            modulation_reason="anti-pattern-introduced",
            modulation_rule="new-anti-pattern",
        )
        out.append(
            (
                change,
                PatternModulation(
                    symbol=ap.symbol,
                    original_category=_verdict_label(Verdict.COMPATIBLE),
                    new_category="risk",
                    rule_id="new-anti-pattern",
                    reason="anti-pattern-introduced",
                    evidence_tier=tier,
                    edges_matched=list(ap.evidence),
                ),
            )
        )
    return out


def _token_changed(
    old: AbiSnapshot, new: AbiSnapshot, alias: str, old_target: str, new_target: str
) -> bool:
    """Whether one typedef named *alias* stopped meaning *old_target*.

    ``typedefs`` keeps a single target per bare name, and many classes declare
    a ``pointer``: a new header can make another class's typedef the one kept.
    The qualified names tell a changed typedef from two different ones. A side
    without them (an old baseline) leaves the bare comparison as it is.
    """
    if canonicalize_literal_exception_suffix(
        old_target
    ) == canonicalize_literal_exception_suffix(new_target):
        return False
    before = old.declarations.typedefs_qualified
    after = new.declarations.typedefs_qualified
    if not before or not after:
        return True
    return any(
        target.strip() == old_target and after.get(name, target).strip() != old_target
        for name, target in before.items()
        if name.rsplit("::", 1)[-1] == alias
    )


def _emit_lost_invariants(
    changes: list[Change],
    old: AbiSnapshot,
    new: AbiSnapshot,
    new_graph: SurfaceGraph,
    old_idioms: dict[str, list[IdiomTag]],
    tier: str,
    new_names: _TypeNameIndex,
) -> list[tuple[Change, PatternModulation]]:
    """OPAQUE_INVARIANT_BROKEN + HANDLE_TYPE_CHANGED (D2.2 transitions)."""
    out: list[tuple[Change, PatternModulation]] = []
    existing = {(c.kind, c.symbol) for c in changes}

    # --- Opaque invariant lost --------------------------------------------
    # Scoped to OPAQUE_POINTER: those are the types whose *layout* callers
    # provably could not observe. A PIMPL wrapper is already a complete,
    # by-value-usable type, so "gains a by-value use" loses nothing for it; a
    # change to a PIMPL wrapper's own layout is caught by the normal layout
    # detectors (and is never demoted — see the PIMPL guard), so it needs no
    # separate transition here.
    # One index over NEW's public signature sites, shared by every name in this
    # loop, instead of one per name: ``_public_pointer_only`` (removed) is the one-shot
    # entry point and rebuilds the index on each call, which is pure waste when
    # a caller asks about many records. Built lazily so a run with no
    # OPAQUE_POINTER tag never pays for it.
    public_use: PublicUseIndex | None = None
    for name, tags in old_idioms.items():
        if not any(t.idiom == Idiom.OPAQUE_POINTER for t in tags):
            continue
        if public_use is None:
            public_use = build_public_use_index(
                new_graph.snapshot.declarations.functions
            )
        new_rec = _exact_record(new_names, name)
        if new_rec is None:
            continue  # removed entirely → handled by TYPE_REMOVED, not this
        # Opacity is lost only when callers can now observe the layout: either
        # the complete definition is now visible (no longer incomplete), or a
        # public function now crosses the type by value. A type that is still
        # incomplete and still crossed only by pointer (or no longer referenced
        # at all) keeps its opacity — emitting a break there is a false positive
        # (e.g. removing the last `Ctx*` use while keeping the forward decl).
        definition_now_visible = not getattr(new_rec, "is_opaque", False)
        referenced, only_pointer = query_public_use(public_use, name)
        by_value_use = referenced and not only_pointer
        if not (definition_now_visible or by_value_use):
            continue
        key = (ChangeKind.OPAQUE_INVARIANT_BROKEN, name)
        if key in existing:
            continue
        why = "now passed by value" if by_value_use else "definition now visible"
        edges = [f"{name} was opaque in old; {why} in new"]
        change = Change(
            kind=ChangeKind.OPAQUE_INVARIANT_BROKEN,
            symbol=name,
            description=(
                f"{name} was an opaque type callers could not observe; its "
                f"layout is now visible (definition exposed or passed by value), "
                f"so its size/fields are now part of the ABI"
            ),
            modulation_reason="opaque-invariant-broken",
            modulation_rule="lost-opaque-invariant",
            # ADR-044 (Codex review): this finding only exists because `name`
            # was tagged OPAQUE_POINTER in `old_idioms`, which itself requires
            # `_public_pointer_only` (removed) to have found a genuine `Visibility.PUBLIC`
            # function referencing it (idioms.py._record_is_opaque_candidate/_opaque_tag) — the same
            # reliable "finding's mere existence already proves the subject is
            # public" signal the other Visibility.PUBLIC-filtered late-detector
            # findings have. apply_pattern_verdicts runs after MarkReachability
            # (via checker._apply_pattern_verdicts_step, well after
            # post_processing.DEFAULT_PIPELINE), so nothing else would ever tag
            # this Change.
            public_reachable=True,
            reachability_state=ReachabilityState.PROVEN_REACHABLE,
            reachability_kind="direct_public_symbol",
        )
        existing.add(key)
        logger.warning("pattern-verdict raise: %s lost opaque invariant", name)
        out.append(
            (
                change,
                PatternModulation(
                    symbol=name,
                    original_category=_verdict_label(Verdict.COMPATIBLE),
                    new_category=_verdict_label(Verdict.COMPATIBLE_WITH_RISK),
                    rule_id="lost-opaque-invariant",
                    reason="opaque-invariant-broken",
                    evidence_tier=tier,
                    edges_matched=edges,
                ),
            )
        )

    # --- Handle token type changed ----------------------------------------
    equivalent_aliases: set[str] | None = None
    dependency = DependencyPresence(old, new)
    tags_of = AliasOwnedTags(old, new)
    for alias, tags in old_idioms.items():
        if not any(t.idiom == Idiom.HANDLE for t in tags):
            continue
        # A dependency's alias is no token this library hands out.
        if dependency.owns_alias(alias):
            continue
        if (
            alias not in old.declarations.typedefs
            or alias not in new.declarations.typedefs
        ):
            continue
        if _is_alias_template(alias, old) and _is_alias_template(alias, new):
            continue  # A pattern spelled with its parameters: no token type.
        old_target = old.declarations.typedefs[alias].strip()
        new_target = new.declarations.typedefs[alias].strip()
        if not _token_changed(old, new, alias, old_target, new_target):
            continue
        if alias_target_changes(alias, old_target, new_target) is not None:
            continue  # An unnamed type: its members are compared on their own.
        if tags_of.same_handle(alias, old_target, new_target):
            continue  # The tag's own finding says what a client loses.
        if equivalent_aliases is None:
            equivalent_aliases = equivalent_callable_aliases(
                old.canonical_ir,
                new.canonical_ir,
                old.declarations.typedefs,
                new.declarations.typedefs,
            )
        if alias in equivalent_aliases or same_alias_target(alias, old, new):
            continue
        key = (ChangeKind.HANDLE_TYPE_CHANGED, alias)
        if key in existing:
            continue
        edges = [f"handle typedef {alias}: {old_target!r} -> {new_target!r}"]
        # ADR-044: deliberately NOT tagged public_reachable, unlike
        # OPAQUE_INVARIANT_BROKEN above. `_recognise_handle` walks
        # `snap.typedefs` (a plain `dict[str, str]`) unconditionally — a
        # typedef alias carries no Visibility field at all (unlike
        # Function/Variable), so there is no reliable signal that `alias`
        # itself is on the public surface rather than an internal typedef the
        # header-based scan merely happened to see. Tagging it would
        # reintroduce the reverted "no reliable signal" heuristic bug (see
        # MANDATORY_TEMPLATE_PARAM_ADDED's identical reasoning).
        # A token whose old and new target clients never saw a definition of
        # keeps its value and its use: only code naming the target notices.
        unseen = retargets_a_handle(alias, old_target, new_target, old, new)
        change = Change(
            kind=ChangeKind.HANDLE_TYPE_CHANGED,
            symbol=alias,
            description=(
                f"opaque handle typedef {alias} changed its underlying token type "
                f"from {old_target!r} to {new_target!r}"
            ),
            old_value=old_target,
            new_value=new_target,
            effective_verdict=Verdict.API_BREAK if unseen else None,
            modulation_reason="handle-token-changed",
            modulation_rule="handle-token-changed",
        )
        existing.add(key)
        logger.warning("pattern-verdict raise: handle %s token type changed", alias)
        out.append(
            (
                change,
                PatternModulation(
                    symbol=alias,
                    original_category=_verdict_label(Verdict.COMPATIBLE),
                    new_category=_verdict_label(
                        Verdict.API_BREAK if unseen else Verdict.BREAKING
                    ),
                    rule_id="handle-token-changed",
                    reason="handle-token-changed",
                    evidence_tier=tier,
                    edges_matched=edges,
                ),
            )
        )

    return out


def _modulate_change(
    c: Change,
    old_idioms: dict[str, list[IdiomTag]],
    new_idioms: dict[str, list[IdiomTag]],
    ap_index: _AntiPatternIndex,
    tier: str,
    demote_allowed: bool,
    old_names: _TypeNameIndex,
    new_names: _TypeNameIndex,
    pimpl_index: _PimplPointeeIndex,
    protected_kinds: frozenset[ChangeKind] = frozenset(),
) -> PatternModulation | None:
    """Apply the per-finding modulation rules; return a ledger row or None."""
    # Never override a frozen-namespace break or a transition we just emitted.
    if c.frozen_namespace_violation is not None:
        return None
    if c.kind in (
        ChangeKind.OPAQUE_INVARIANT_BROKEN,
        ChangeKind.HANDLE_TYPE_CHANGED,
        ChangeKind.PUBLIC_API_EXPOSES_STL_BY_VALUE,
        ChangeKind.POLYMORPHIC_TYPE_NON_VIRTUAL_DTOR,
    ):
        return None
    if c.effective_verdict is not None:
        return None

    # A user policy override on this kind is authoritative — never let an
    # automated demotion lower a finding the user explicitly reclassified
    # (ADR-027 review). Raises/annotations below still apply.
    if c.kind in _LAYOUT_KINDS and c.kind not in protected_kinds:
        # Rule: opaque-pointer layout (demote).
        if demote_allowed:
            tag_old = _has_idiom(old_idioms, c.symbol, Idiom.OPAQUE_POINTER, old_names)
            tag_new = _has_idiom(new_idioms, c.symbol, Idiom.OPAQUE_POINTER, new_names)
            if (
                tag_old is not None
                and tag_new is not None
                and tag_old.definition_hidden
                and tag_new.definition_hidden
            ):
                return _demote(
                    c,
                    "opaque-pointer-layout",
                    "opaque-by-construction",
                    tier,
                    list(tag_new.evidence),
                )
            # Rule: PIMPL pointee-only (demote).
            pimpl = _pimpl_pointee_match(c.symbol, pimpl_index, new_idioms, new_names)
            if pimpl is not None:
                return _demote(
                    c,
                    "pimpl-pointee-only",
                    "pimpl-impl-hidden",
                    tier,
                    pimpl,
                )

    # Rule: anti-pattern raise (annotate; never hides).
    note = _antipattern_annotation(c, ap_index)
    if note is not None:
        rule_id, edges = note
        # Pure annotation: the finding's category is unchanged (a raise can
        # never hide), so original == new in the ledger.
        cat = "annotated"
        c.modulation_reason = c.modulation_reason or "anti-pattern-elevated-risk"
        c.modulation_rule = c.modulation_rule or rule_id
        return PatternModulation(
            symbol=c.symbol,
            original_category=cat,
            new_category=cat,
            rule_id=rule_id,
            reason="anti-pattern-elevated-risk",
            evidence_tier=tier,
            edges_matched=edges,
        )
    return None


def _demote(
    c: Change,
    rule_id: str,
    reason: str,
    tier: str,
    edges: list[str],
) -> PatternModulation:
    original = "breaking"
    c.effective_verdict = Verdict.COMPATIBLE
    c.modulation_reason = reason
    c.modulation_rule = rule_id
    logger.warning(
        "pattern-verdict demote: %s (%s) -> compatible [%s]",
        c.symbol,
        c.kind.value,
        reason,
    )
    return PatternModulation(
        symbol=c.symbol,
        original_category=original,
        new_category="compatible",
        rule_id=rule_id,
        reason=reason,
        evidence_tier=tier,
        edges_matched=edges,
    )


def _pimpl_pointee_match(
    pointee: str,
    pimpl_index: _PimplPointeeIndex,
    new_idioms: dict[str, list[IdiomTag]],
    new_names: _TypeNameIndex,
) -> list[str] | None:
    """Return evidence if *pointee* is the hidden impl of a PIMPL wrapper whose
    own layout is unchanged across both snapshots (D4.1 PIMPL guard).

    Matching is exact-qualified first. It falls back to the unqualified short
    name only when (a) exactly one PIMPL wrapper has a pointee with that short
    name **and** (b) the short name is unambiguous among the snapshot's own
    types — because ``_recognise_pimpl`` may record an unqualified
    ``hidden_pointee`` (``Impl *``). Without (b), a real break on ``ns1::Impl``
    could be demoted using a wrapper whose ``Impl *`` actually meant
    ``ns2::Impl`` (ADR-027 review).
    """
    short = pointee.rsplit("::", 1)[-1]
    pointee_unambiguous = new_names.short_name_count(short) <= 1
    exact = pimpl_index.by_exact.get(pointee, [])
    # Consulted only when nothing matched exactly, so no entry in this bucket
    # can carry the exact spelling.
    short_matches = pimpl_index.by_short.get(short, [])
    if exact:
        candidates = exact
    elif len(short_matches) == 1 and pointee_unambiguous:
        candidates = short_matches
    else:
        return None  # no match, or an ambiguous short name → do not demote
    for wrapper, t in candidates:
        # Find the matching wrapper tag in new and require identical layout.
        new_tag = _has_idiom(new_idioms, wrapper, Idiom.PIMPL, new_names)
        if new_tag is None:
            continue
        if t.layout_signature != new_tag.layout_signature:
            # The wrapper's own layout changed — that is a real break.
            continue
        return [
            f"{pointee} is the hidden impl of PIMPL {wrapper}; "
            f"wrapper layout byte-identical across versions"
        ]
    return None


class _PimplPointeeIndex:
    """OLD's PIMPL tags keyed by exact and by short hidden-pointee spelling.

    Built once per comparison so the per-finding PIMPL guard no longer
    rescans every idiom tag for every layout finding. Each bucket keeps
    *old_idioms*' iteration order, so the first matching wrapper -- and with
    it the emitted evidence -- is unchanged.
    """

    __slots__ = ("by_exact", "by_short")

    def __init__(self, old_idioms: dict[str, list[IdiomTag]]) -> None:
        self.by_exact: dict[str, list[tuple[str, IdiomTag]]] = {}
        self.by_short: dict[str, list[tuple[str, IdiomTag]]] = {}
        for wrapper, tags in old_idioms.items():
            for t in tags:
                if t.idiom != Idiom.PIMPL or t.hidden_pointee is None:
                    continue
                self.by_exact.setdefault(t.hidden_pointee, []).append((wrapper, t))
                self.by_short.setdefault(
                    t.hidden_pointee.rsplit("::", 1)[-1], []
                ).append((wrapper, t))


class _AntiPatternIndex:
    """*new_aps* keyed by exact and by short (last ``::`` segment) symbol.

    Built once per comparison: the per-finding lookup used to rescan every
    anti-pattern twice per change (an ``rsplit`` per anti-pattern per
    change), quadratic on a large finding set. Each bucket keeps
    *new_aps*' order, so the matched evidence is unchanged.
    """

    __slots__ = ("by_exact", "by_short")

    def __init__(self, new_aps: Iterable[AntiPattern]) -> None:
        self.by_exact: dict[str, list[AntiPattern]] = {}
        self.by_short: dict[str, list[AntiPattern]] = {}
        for ap in new_aps:
            self.by_exact.setdefault(ap.symbol, []).append(ap)
            self.by_short.setdefault(ap.symbol.rsplit("::", 1)[-1], []).append(ap)


def _antipattern_annotation(
    c: Change, ap_index: _AntiPatternIndex
) -> tuple[str, list[str]] | None:
    """If *c* sits on a recognised ABI anti-pattern surface, return (rule, edges).

    This is a pure annotation (a raise that can never hide a finding), but it
    still matches exact-qualified first and only falls back to an unqualified
    short name when that name is unambiguous among the anti-patterns, so the
    disclosed evidence always belongs to the finding it annotates.
    """
    exact = ap_index.by_exact.get(c.symbol, [])
    short_aps = ap_index.by_short.get(c.symbol.rsplit("::", 1)[-1], [])
    matched = exact if exact else (short_aps if len(short_aps) == 1 else [])
    if not matched:
        return None
    edges: list[str] = []
    for ap in matched:
        edges.extend(ap.evidence)
    return "anti-pattern-raise", edges
