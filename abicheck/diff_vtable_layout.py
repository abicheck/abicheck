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

"""G23 Phase B2 — L1 DWARF vtable-group reconstruction.

Phase B1 (``diff_elf_layout``) recovers multi-inheritance vtable breaks from
``.dynsym`` thunk/VTT symbols alone (L0). This module adds the *L1* view:
reconstructing the per-class vtable-group structure from DWARF inheritance
(``bases`` / ``virtual_bases`` / ``vtable`` on :class:`RecordType`) so we can
name two breaks the per-type field/base diff cannot see, both of which arise
from a change in a *base* rather than in the class itself:

* ``secondary_vtable_group_changed`` — in the Itanium C++ ABI a polymorphic
  non-primary base contributes its own *secondary* vtable group. Whether a
  direct or virtual base owns a secondary group depends on whether that base is
  polymorphic. If a base gains or loses virtual functions, the derived class's
  set of secondary groups changes **even though the derived class's own base
  declaration list is untouched** — a cross-type effect the per-type diff (which
  only compares the unchanged derived class) misses. Guarded so it never fires
  when the derived class's own bases moved (``base_class_position_changed`` /
  ``type_base_changed`` own that case).

* ``virtual_base_offset_changed`` — a pure reorder of virtual bases (same set,
  different order) shifts the virtual-base offset table, so ``this`` adjustments
  baked into old binaries reach the wrong subobject. The existing
  ``base_class_position_changed`` only inspects *non-virtual* bases, so a virtual
  reorder is invisible to it.

Everything is reconstructed from fields already on the snapshot, so no DWARF /
serialization re-plumbing is needed. Every comparison is tri-state guarded:
when a base's polymorphism cannot be determined (its type is absent on that
side — e.g. an evidence-tier downgrade to symbols-only), the reconstruction
returns ``None`` and no finding is emitted, degrading to B1's L0 view rather
than fabricating a break.
"""

from __future__ import annotations

from collections.abc import Mapping

from .compare.native_record_layout import (
    observed_virtual_base_change,
    observed_vtable_changes,
)
from .compare.type_map_pair import TypeMap
from .compare.vtable_evidence import castxml_operator_polymorphic_types
from .detector_registry import registry
from .diff_helpers import build_type_map, lookup_matched_type, make_change
from .diff_types_vtable import _virtual_signatures_by_owner
from .model import (
    AbiSnapshot,
    FactStatus,
    RecordType,
    fact_confirmed_true,
    is_non_abi_surface_type,
    resolved_fact_value,
    stdlib_namespaces_excluded,
)
from .model.change import Change
from .model.change_catalog.kinds import ChangeKind
from .model.snapshot_reliability import family_reliable


def _type_map(snap: AbiSnapshot) -> TypeMap[RecordType]:
    """*snap*'s records under the canonical old/new identity (ADR-045's
    ``TypeMap``: qualified key, collision-safe bare alias) -- ADR-063 2B.
    A bare-``name`` dict let two records sharing a leaf spelling
    (``ns1::Impl``/``ns2::Impl``) overwrite each other, pairing and base
    lookups then reading whichever was visited last."""
    return build_type_map(snap.declarations.types)


def _is_polymorphic(
    name: str,
    types: Mapping[str, RecordType],
    memo: dict[str, bool | None],
    *,
    vtable_facts_reliable: bool = True,
    virtual_owner_index: Mapping[str, set[str]] | None = None,
) -> bool | None:
    """Whether class *name* is polymorphic (owns/inherits a vtable).

    Returns ``None`` when it cannot be determined — the named type is absent
    from *types* (unknown), so its polymorphism (and thus the derived class's
    group structure) is indeterminate and callers must skip the finding.

    An empty own ``vtable``/``virtual_bases`` also reads as indeterminate
    (not confidently ``False``) when *this record's own* ``vtable_fact``
    wasn't actually confirmed complete (ADR-063 Phase 5B — direct
    ``FactStatus`` read, replacing an implicit reliance on the value
    alone). This closes a real, previously-unguarded gap: a persisted,
    pre-v21 direct-clang snapshot's ``vtable`` is unconditionally ``[]``
    for *every* record regardless of real polymorphism (``AbiSnapshot.
    clang_vtable_facts_reliable``'s own docstring; ``diff_types_vtable``/
    ``diff_layout`` already gate their own vtable reads on that flag, but
    this module never did) — without this check, a genuinely-polymorphic
    base read from such a snapshot silently contributed no secondary
    vtable group here, with nothing to catch it. ``virtual_bases_fact``
    carries no equivalent known-unreliable-producer history (unlike
    ``vtable_fact``, no producer has ever been shown to emit a placeholder
    value for it), so only ``vtable_fact`` needs this direct check — a
    real positive read from either field (or from the transitive base walk
    below) still settles the question regardless of this record's own
    ``vtable_fact`` status, since that positive evidence doesn't depend on
    the record's own vtable being trustworthy at all.

    Only a ``PRESENT`` status earns the empty reading trust — ``PARTIAL``
    does not (Codex review, this slice): an empty *partial* vtable list
    means only the observed portion is empty, not that the class owns no
    virtuals at all, the same discipline ``diff_cxx_rules.
    _fact_str_list_confirmed`` already applies to ``bases``/
    ``virtual_bases`` for the identical reason (a list-typed fact's
    uncovered remainder could hold the very entry that would answer the
    question). No real producer emits ``Fact.partial(...)`` for
    ``vtable_fact`` today (only ``vptr_offset_bits_fact`` — a scalar, not a
    list, so its own ``PARTIAL`` reading carries no "uncovered remainder"
    risk — is ever partial), but this function does not assume that stays
    true.

    *vtable_facts_reliable* (Codex review, this slice) is the same
    whole-snapshot flag (``the stale 'clang_vtable' fact family (model.snapshot_reliability)``)
    ``diff_layout``/``diff_types_vtable`` already thread through their own
    vtable reads — layered *alongside* the per-record ``FactStatus`` check
    above, not instead of it. In every real pipeline the two agree (a
    legacy pre-v21 clang-producer load's ``storage.fact_backfill`` always
    corrects every affected record's ``vtable_fact`` to ``NOT_COLLECTED``
    in the same pass that sets this flag ``False``, and no other code path
    sets it ``False`` at all), so this is defense in depth for a
    hand-constructed or future snapshot that could set the two out of
    sync, not a fix for an observed gap.

    A confirmed ``is_standard_layout=True`` -- or, equally conclusively
    (Codex review, fresh evidence, second round), a confirmed
    ``is_trivially_copyable=True`` -- is a third, independent way to trust
    the empty reading (mirrors ``diff_layout._check_vptr_introduced``'s
    identical fallback): the C++ standard-layout requirement excludes
    virtual functions and virtual base classes transitively, and trivial
    copyability requires every special member function to be trivial,
    which itself requires no virtual functions/virtual base classes -- so
    either trait alone conclusively proves *this record's own* vtable is
    empty even when ``vtable_fact`` itself wasn't collected. Either only
    substitutes for the ``vtable_fact`` check above, not for the
    transitive base walk below — a base whose *own* evidence is missing
    still degrades that base to indeterminate on its own terms.

    A confirmed, *non-``None``* ``vptr_offset_bits`` is a fourth,
    unconditionally-safe positive-evidence path (Codex review, fresh
    evidence, third round) — the mirror image of the already-rejected
    "confirmed ``None`` proves absence" findings on this same guard's
    sibling in ``diff_layout.py``: a *real* recorded vptr offset can only
    exist if the class genuinely owns a vptr somewhere in its hierarchy, so
    it settles the question the same unconditional way ``vtable``/
    ``virtual_bases`` reading non-empty already does, regardless of this
    record's own ``vtable_fact`` status. Unlike a confirmed ``None`` (which
    stays ambiguous per the tri-state reasoning above), there is no
    corresponding ambiguity in the positive direction. ``PARTIAL`` earns
    the same trust as ``PRESENT`` here, matching ``diff_layout.
    _check_vptr_introduced``'s own permissive treatment of this field: it
    is a scalar, not a list, so its own ``PARTIAL`` reading carries no
    "uncovered remainder" risk, and the direct-clang header-AST backend
    never emits anything but ``PARTIAL`` for it.

    A confirmed ``is_abstract=True`` is a fifth, equally unconditional
    positive-evidence path (Codex review, fresh evidence, fourth round): a
    C++ abstract class has at least one pure virtual function (its own, or
    an unoverridden one inherited from a base), and a pure virtual function
    is still a *virtual* function -- so abstractness alone proves
    polymorphism regardless of ``vtable_fact``'s status. Unlike
    ``vptr_offset_bits_fact``, ``is_abstract_fact`` carries no known
    unreliable-producer history tied to ``vtable_facts_reliable`` (no
    ``storage.fact_backfill`` rule exists for it at all), so this check is
    not gated on that flag -- the same treatment ``virtual_bases_fact``
    already gets above, for the identical reason.

    *virtual_owner_index* -- an optional ``diff_types_vtable._virtual_
    signatures_by_owner(snapshot.function_map)`` (Codex review, fresh
    evidence, fifth round) -- supplies a sixth positive-evidence path:
    ``snapshot.functions`` is a separate evidence stream from the class
    DIE's virtual-method children (``RecordType.vtable``), the same
    "different projection of the same debug info" independence
    ``diff_types_vtable._vtable_transition_is_evidenced`` already relies on
    for its own second branch -- so a retained ``Function`` with
    ``is_virtual=True`` owned by this class proves polymorphism even when
    ``vtable_fact`` itself is uncollected. Matches by *exact* qualified
    identity (``rec.qualified_name or rec.name``, the same pattern
    ``diff_layout._index`` uses), not the eager namespace-suffix matching
    ``_vtable_transition_is_evidenced`` gets away with for its own
    suppression-oriented purpose -- unlike that caller, a match here
    becomes an unconditional affirmative ``True``, so two unrelated classes
    sharing only a leaf name (``ns1::Foo``/``ns2::Foo``) could otherwise
    fabricate polymorphism (Codex review, fresh evidence, sixth round).
    Pre-indexed by owner once per snapshot (rather than each query
    rescanning the whole function map) since a large hierarchy can query
    many distinct owners against the same mapping (Codex review, fresh
    evidence, seventh round).

    Gated on ``not vtable_facts_reliable`` (Codex review, fresh evidence,
    eighth round) -- narrower than every other positive-evidence path
    above, deliberately: unlike ``vtable``/``vptr_offset_bits``/
    ``is_abstract``, a retained ``Function.is_virtual`` can itself be
    DWARF-sourced, and DWARF's own per-translation-unit coverage loss is
    exactly the same false-positive class ``diff_types_vtable.py``'s own
    module docstring extensively documents and explicitly accepts as
    unfixed for its "class's own virtual functions" branch. There, a
    spurious mismatch only ever widens "keep this finding" (never fabricate
    one) -- the safe direction for a suppression check. Here a spurious
    match directly settles this record's own polymorphism, which can
    fabricate a `SECONDARY_VTABLE_GROUP_CHANGED` the derived class never
    actually had, if the *other* side happens to have an independent
    per-TU capture gap of its own. Restricting to `vtable_facts_reliable
    =False` scopes this path to its actual motivating case -- a legacy
    pre-v21 *direct-clang* (header-AST) snapshot, whose ``Function``
    entries are parsed from the whole header in one pass and so never
    suffer DWARF's incremental per-TU coverage problem at all. Outside that
    scope this path declines (returns to indeterminate/other checks),
    which is always the safe direction.
    """
    if name in memo:
        return memo[name]
    rec = types.get(name)
    if rec is None:
        memo[name] = None
        return None
    vtable = resolved_fact_value(rec.vtable_fact, [])
    virtual_bases = resolved_fact_value(rec.virtual_bases_fact, [])
    vptr_fact = rec.vptr_offset_bits_fact
    own_vptr_confirmed_present = (
        vtable_facts_reliable
        and vptr_fact is not None
        and vptr_fact.is_present
        and vptr_fact.value is not None
    )
    own_confirmed_abstract = fact_confirmed_true(rec.is_abstract_fact)
    own_has_retained_virtual_function = (
        not vtable_facts_reliable
        and virtual_owner_index is not None
        and bool(virtual_owner_index.get(rec.qualified_name or rec.name))
    )
    if (
        vtable
        or virtual_bases
        or own_vptr_confirmed_present
        or own_confirmed_abstract
        or own_has_retained_virtual_function
    ):
        memo[name] = True
        return True
    vtable_fact = rec.vtable_fact
    own_confirmed_non_polymorphic_by_other_trait = fact_confirmed_true(
        rec.is_standard_layout_fact
    ) or fact_confirmed_true(rec.is_trivially_copyable_fact)
    own_vtable_confirmed_empty = (
        own_confirmed_non_polymorphic_by_other_trait
        or vtable_facts_reliable
        and (vtable_fact is None or vtable_fact.status is FactStatus.PRESENT)
    )
    # Guard against inheritance cycles (malformed input): assume non-polymorphic
    # while resolving, overwrite below.
    memo[name] = False
    bases = resolved_fact_value(rec.bases_fact, [])
    for base in bases:
        sub = _is_polymorphic(
            base,
            types,
            memo,
            vtable_facts_reliable=vtable_facts_reliable,
            virtual_owner_index=virtual_owner_index,
        )
        if sub is None:
            memo[name] = None
            return None
        if sub:
            memo[name] = True
            return True
    if not own_vtable_confirmed_empty:
        memo[name] = None
        return None
    return False


def _secondary_groups(
    rec: RecordType,
    types: Mapping[str, RecordType],
    memo: dict[str, bool | None],
    *,
    vtable_facts_reliable: bool = True,
    virtual_owner_index: Mapping[str, set[str]] | None = None,
) -> list[str] | None:
    """Ordered list of base names that own a *secondary* vtable group.

    Itanium C++ ABI: the *primary* base is the first polymorphic direct
    non-virtual base (it shares the derived class's primary vtable). Every other
    polymorphic direct non-virtual base, then every polymorphic virtual base,
    contributes a secondary group in that order. Returns ``None`` if any base's
    polymorphism is indeterminate.

    *vtable_facts_reliable*/*virtual_owner_index* are threaded straight into
    ``_is_polymorphic`` — see that function's own docstring.
    """
    primary_taken = False
    groups: list[str] = []
    bases = resolved_fact_value(rec.bases_fact, [])
    virtual_bases = resolved_fact_value(rec.virtual_bases_fact, [])
    for base in bases:  # direct, non-virtual, in declaration order
        poly = _is_polymorphic(
            base,
            types,
            memo,
            vtable_facts_reliable=vtable_facts_reliable,
            virtual_owner_index=virtual_owner_index,
        )
        if poly is None:
            return None
        if not poly:
            continue
        if not primary_taken:
            primary_taken = True  # first polymorphic non-virtual base is primary
            continue
        groups.append(base)
    for vbase in virtual_bases:
        poly = _is_polymorphic(
            vbase,
            types,
            memo,
            vtable_facts_reliable=vtable_facts_reliable,
            virtual_owner_index=virtual_owner_index,
        )
        if poly is None:
            return None
        if poly:
            groups.append(vbase)
    return groups


def _vtable_layout_support(
    old: AbiSnapshot, new: AbiSnapshot
) -> tuple[bool, str | None]:
    """Support gate for ``vtable_layout``: inheritance needs type metadata.

    Refused for either of two distinct reasons, named separately. A side in
    ``elf_only_mode`` is not comparable even when it happens to carry types
    (the dumper marks some DWARF-backed libraries that way), so "missing type
    metadata" would be false for it; a side with no types is the other case.
    """
    if old.elf_only_mode or new.elf_only_mode:
        return False, (
            "a side was dumped in elf_only_mode, so its class inheritance is "
            "not comparable (inheritance needs DWARF or header type metadata)"
        )
    if not old.declarations.types or not new.declarations.types:
        return False, "missing DWARF/header type metadata on one side (inheritance)"
    return True, None


@registry.detector("vtable_layout", requires_support=_vtable_layout_support)
def _diff_vtable_layout(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Reconstruct and diff per-class vtable-group structure (B2)."""
    old_types = _type_map(old)
    new_types = _type_map(new)
    # Older CastXML could leave only the method-level polymorphism witness.
    old_memo: dict[str, bool | None] = dict.fromkeys(
        (
            castxml_operator_polymorphic_types(old)
            if old.ast_producer == "castxml"
            else frozenset()
        ),
        True,
    )
    new_memo: dict[str, bool | None] = dict.fromkeys(
        (
            castxml_operator_polymorphic_types(new)
            if new.ast_producer == "castxml"
            else frozenset()
        ),
        True,
    )
    changes: list[Change] = []
    # Keep *all* types in the maps above so polymorphism/base lookups can resolve
    # transitive std:: / anonymous bases, but only *emit* findings for classes on
    # the inspected library's own ABI surface — otherwise a reorder inside a
    # debug-only std:: record would surface as a BREAKING finding for a library
    # that does not own it (mirrors _is_abi_surface_type in diff_types.py).
    exclude_stdlib = stdlib_namespaces_excluded(old, new)
    # Only ever consulted by _is_polymorphic when vtable_facts_reliable is
    # False for that side (see its own docstring) -- skip the one-time
    # O(functions) index build entirely for the overwhelmingly common
    # reliable-producer case.
    old_virtual_owner_index = (
        _virtual_signatures_by_owner(old.function_map)
        if not family_reliable(old, "clang_vtable")
        else None
    )
    new_virtual_owner_index = (
        _virtual_signatures_by_owner(new.function_map)
        if not family_reliable(new, "clang_vtable")
        else None
    )

    # Paired through the same `lookup_matched_type` `diff_types` uses, so this
    # detector and the per-type diff agree on which records are "the same
    # class" (a namespace move is a removal plus an addition, never a pair).
    # Emitted symbols stay the bare declaration name, as `diff_types`' do.
    for key in sorted(old_types):
        o = old_types[key]
        n = lookup_matched_type(old_types, new_types, o)
        if n is None:
            continue
        name = o.name
        if is_non_abi_surface_type(name, exclude_stdlib_namespaces=exclude_stdlib):
            continue
        o_bases = resolved_fact_value(o.bases_fact, [])
        n_bases = resolved_fact_value(n.bases_fact, [])
        o_virtual_bases = resolved_fact_value(o.virtual_bases_fact, [])
        n_virtual_bases = resolved_fact_value(n.virtual_bases_fact, [])
        native_offsets, offset_change = observed_virtual_base_change(o, n)
        if offset_change is not None:
            changes.append(offset_change)
        native_tables = observed_vtable_changes(o, n)
        if native_tables is not None:
            changes.extend(native_tables)

        # ── virtual_base_offset_changed ──────────────────────────────────────
        # A same-set reorder of virtual bases; not covered by the non-virtual
        # base_class_position_changed check.
        if (
            not native_offsets
            and len(o_virtual_bases) > 1
            and set(o_virtual_bases) == set(n_virtual_bases)
            and o_virtual_bases != n_virtual_bases
        ):
            changes.append(
                make_change(
                    ChangeKind.VIRTUAL_BASE_OFFSET_CHANGED,
                    symbol=name,
                    name=name,
                    old=", ".join(o_virtual_bases),
                    new=", ".join(n_virtual_bases),
                    entity_id=o.entity_id or n.entity_id,
                )
            )

        # ── secondary_vtable_group_changed ───────────────────────────────────
        # Only when the class's own base declaration lists are unchanged — a
        # moved base is already reported by base_class_position_changed /
        # type_base_changed, so this is reserved for the cross-type case where a
        # base's *polymorphism* changed underneath an otherwise-stable class.
        #
        # Known limitation (accepted, matches B2's best-effort tri-state design):
        # a base whose vtable is captured in only ONE side's DWARF — its virtual
        # methods live in a CU present in only one of the two libraries — flips
        # _is_polymorphic and is indistinguishable here from a base that genuinely
        # gained/lost virtuals (both look like an empty→populated vtable). The
        # entirely-missing-base case is already skipped (tri-state None); this
        # residual asymmetric-capture case would need cross-CU completeness
        # tracking to resolve, and the *real* change (if any) is independently
        # reported on the base type itself.
        if (
            native_tables is None
            and o_bases == n_bases
            and o_virtual_bases == n_virtual_bases
        ):
            og = _secondary_groups(
                o,
                old_types,
                old_memo,
                vtable_facts_reliable=family_reliable(old, "clang_vtable"),
                virtual_owner_index=old_virtual_owner_index,
            )
            ng = _secondary_groups(
                n,
                new_types,
                new_memo,
                vtable_facts_reliable=family_reliable(new, "clang_vtable"),
                virtual_owner_index=new_virtual_owner_index,
            )
            if og is not None and ng is not None and og != ng:
                changes.append(
                    make_change(
                        ChangeKind.SECONDARY_VTABLE_GROUP_CHANGED,
                        symbol=name,
                        name=name,
                        old=", ".join(og) or "(none)",
                        new=", ".join(ng) or "(none)",
                        entity_id=o.entity_id or n.entity_id,
                    )
                )

    return changes
