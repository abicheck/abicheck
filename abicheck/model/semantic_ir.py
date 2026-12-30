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

"""``SemanticIR``/``CanonicalEntity`` — the one canonical IR between the
extraction backends and the checker (ADR-063 Phase 6).

This module is Phase 6's *first* step, deliberately: the plan
(``docs/contribute/plans/one-semantic-pipeline.md``, "Phase 6") requires the
IR itself to be defined and tested before any backend parser is narrowed to
feed it, so the per-backend migrations converge on one shape rather than
each backend's own reading of "canonical" behind a shared name.

**Keyed by ``OccurrenceId``, not collapsed to one entry per ``EntityId``.**
A complete definition and an incomplete/ODR-duplicate declaration can
legitimately share one :class:`~abicheck.model.identity.EntityId` while
carrying different availability, origin, or producer facts;
a one-entry-per-identity map would overwrite or merge that evidence away
before comparison ever saw it. :meth:`SemanticIR.canonical_entities` is the
explicit, separate reduction for a consumer that genuinely wants one view
per identity — never the only shape this IR offers, and never the shape the
legacy ``AbiSnapshot.functions``/``types``/... projection is built from.

**``CanonicalEntity`` carries no identity of its own.** No ``ScopePath``, no
``EntityId``, no ``OccurrenceId`` field: identity lives exclusively in the
mapping's key, so a normalizer or deserializer bug cannot produce a mapping
whose key names one scope and whose value reports another (ADR-063's
governing invariant — one concept, one representation). A caller that needs
an entity's scope reads it off the key it was retrieved with
(``occurrence_id.entity_id.scope``); a function handing a
:class:`CanonicalEntity` to a caller without that key in scope returns the
*pair*, never a value carrying a second copy of what the key already states.

Leaf module: depends only on ``model.fact``/``model.availability``/
``model.identity``/``model.occurrence``, per ADR-063 D10.
"""

from __future__ import annotations

import ast
from collections.abc import Callable, Iterable, Mapping
from dataclasses import InitVar, dataclass, field, fields
from typing import Any

from .declaration_store import Declarations
from .fact import Fact
from .frozen_mapping import FrozenMapping
from .identity import EntityId, _packed
from .occurrence import OccurrenceId, canonical_key
from .slot_state import bound_slot_state

__all__ = [
    "CV_QUALIFIER_ORDER",
    "CanonicalEntity",
    "PROJECTION_FIELD_NAMES",
    "SemanticIR",
    "canonical_cv_qualification",
    "conflict_value_strings",
    "renumber_conflict_keys",
    "semantic_ir_conflict_key",
]

#: The canonical order CV-qualifiers are rendered in, so two backends
#: spelling the same qualification in different orders (``const volatile``
#: vs. ``volatile const``) produce one value, not two. Ordering — rather
#: than a set — keeps the field a plain, JSON-round-trippable tuple while
#: still being canonical.
CV_QUALIFIER_ORDER = ("const", "volatile", "restrict")


def canonical_cv_qualification(spellings: Iterable[str]) -> tuple[str, ...]:
    """Canonicalize CV-qualifier *spellings* into :data:`CV_QUALIFIER_ORDER`
    order, deduplicated, ignoring surrounding whitespace and empty entries.

    Raises ``ValueError`` for a qualifier this vocabulary does not name — a
    silently-dropped unknown qualifier would be exactly the "two backends,
    two readings of canonical" outcome this IR exists to prevent.
    """
    seen: set[str] = set()
    for raw in spellings:
        spelling = raw.strip()
        if not spelling:
            continue
        if spelling not in CV_QUALIFIER_ORDER:
            raise ValueError(
                f"unknown CV-qualifier {spelling!r} "
                f"(known: {', '.join(CV_QUALIFIER_ORDER)})"
            )
        seen.add(spelling)
    return tuple(q for q in CV_QUALIFIER_ORDER if q in seen)


#: The ``CanonicalEntity`` fields the function-signature cohort
#: (``semantic_ir_function_signature``, which re-exports it) owns, in
#: declaration order. Defined here because that module imports this one.
SIGNATURE_FIELDS = (
    "return_type_spelling",
    "resolved_pack_index_return",
    "parameter_type_spellings",
    "resolved_pack_index_types",
    "parameter_kinds",
    "ref_qualifier",
    "is_variadic",
    # The function-qualifier cohort (same projection formula).
    "is_extern_c",
    "is_noexcept",
    "is_virtual",
    "is_explicit",
    "is_hidden_friend",
    "hidden_friend_owner",
    "contract_attributes",
    "exception_spec",
    "vtable_index",
    "is_override",
    "is_inline",
    "is_deleted",
    "deleted_from_dwarf",
    # The parameter cohort.
    "parameter_names",
    "parameter_defaults",
    "parameter_pointer_depths",
    "parameter_restrict",
    "parameter_va_list",
    "return_pointer_depth",
)


_FIELD_NAMES: dict[type, tuple[str, ...]] = {}

#: The comparison-time projection facts (function signature, qualifier,
#: parameter and declaration cohorts). Derived from the declaration store at
#: comparison time and never persisted (``storage/semantic_ir_codec``), so
#: nothing that must agree between a fresh and a reloaded IR -- the
#: :meth:`SemanticIR.canonical_entities` ranking -- may count them. Equal to
#: ``SIGNATURE_FIELDS`` + ``DECLARATION_FIELDS`` (asserted by a test; the
#: latter spelled here because its module imports this one).
PROJECTION_FIELD_NAMES = frozenset(
    {*SIGNATURE_FIELDS, "deprecated", "access", "declared_alignment_bits"}
)

#: Every ``CanonicalEntity`` fact's default: the one shared ``NOT_COLLECTED``
#: instance ``Fact.not_collected()`` already returns. A constant rather than a
#: ``default_factory`` per field, since an entity is built per declaration and
#: most of its ~45 facts are left at the default.
_NOT_COLLECTED: Fact[Any] = Fact.not_collected()


def _fact_field_names(cls: type) -> tuple[str, ...]:
    """*cls*'s ``Fact``-annotated field names, in declaration order (resolved
    once per class: ``dataclasses.fields()`` per call was most of
    ``__post_init__``'s cost on a large snapshot). Annotations are strings
    under ``from __future__ import annotations``."""
    names = _FIELD_NAMES.get(cls)
    if names is None:
        names = _FIELD_NAMES[cls] = tuple(
            f.name for f in fields(cls) if str(f.type).startswith("Fact")
        )
    return names


#: The int-valued ``CanonicalEntity`` facts.
_INT_FACTS = frozenset(
    {
        "size_bits",
        "alignment_bits",
        "vtable_index",
        "declared_alignment_bits",
        "return_pointer_depth",
        "resolved_integer_value",
    }
)
#: The bool-valued ``CanonicalEntity`` facts.
_BOOL_FACTS = frozenset(
    (
        "is_variadic",
        "is_extern_c",
        "is_noexcept",
        "is_virtual",
        "is_explicit",
        "is_hidden_friend",
        "is_override",
        "is_inline",
        "is_deleted",
        "deleted_from_dwarf",
    )
)


@bound_slot_state
@dataclass(frozen=True, slots=True)
class CanonicalEntity:
    """One occurrence's canonicalized, backend-independent payload.

    Every semantic field is a :class:`~abicheck.model.fact.Fact`, so a
    backend that structurally cannot produce one states
    ``Fact.unsupported()`` rather than a default a reader would mistake for
    a confirmed value (ADR-063 Phase 0). ``producer`` is *not* a fact: it
    names which backend produced this payload (``"castxml"``/``"clang"``/
    ``"dwarf"``/``"pdb"``/``"btf"``/``"ctf"``, or ``"hybrid"`` for an
    occurrence the hybrid merge backfilled across two backends), and is
    empty for a hand-constructed entity with no backend behind it.
    """

    #: The canonical spelling of the declaration's own type (a record's
    #: canonical qualified name, a function's canonical signature spelling,
    #: a typedef's canonical underlying type), after anonymous-marker,
    #: closure-identity and namespace-join canonicalization.
    canonical_spelling: Fact[str]
    #: CastXML omits ref and exception qualifiers on direct callable pointer
    #: typedef targets. The Clang join supplies their suffix; an empty string
    #: confirms no ref qualifier and a potentially throwing type.
    callable_alias_suffix: Fact[str] = field(default=_NOT_COLLECTED, kw_only=True)
    #: Clang's resolved target of a direct callable pointer alias. The
    #: declaration's written target remains in canonical_spelling.
    callable_alias_target: Fact[str] = field(default=_NOT_COLLECTED, kw_only=True)
    #: Compiler-resolved qualified name of a named record denoted by a
    #: typedef's qualified target. Its written spelling remains above.
    record_alias_target: Fact[str] = field(default=_NOT_COLLECTED, kw_only=True)
    #: Structural spelling of a supported callable target with optional nesting.
    nested_callable_alias_signature: Fact[str] = field(
        default=_NOT_COLLECTED, kw_only=True
    )
    #: The canonical, ordered template-argument spellings, empty for a
    #: non-template declaration (``Fact.present(())``, which is a *confirmed*
    #: absence — distinct from ``Fact.not_collected()``).
    template_arguments: Fact[tuple[str, ...]] = _NOT_COLLECTED
    #: CV-qualification in :data:`CV_QUALIFIER_ORDER` order — see
    #: :func:`canonical_cv_qualification`.
    cv_qualification: Fact[tuple[str, ...]] = _NOT_COLLECTED
    #: A record's ``sizeof`` and alignment, in bits (ADR-063 6B, record-layout
    #: cohort). ``NOT_COLLECTED`` for every non-record kind and for a record
    #: whose producer established no layout (an opaque declaration, a clang
    #: record DWARF could not fill); a present value is always an ``int``.
    #: See ``model/semantic_ir_record_layout.py`` for how these are kept in
    #: step with the ``RecordType`` they describe.
    size_bits: Fact[int] = _NOT_COLLECTED
    alignment_bits: Fact[int] = _NOT_COLLECTED
    #: A function's signature, per position (ADR-063 6B, function-signature
    #: cohort). ``NOT_COLLECTED`` for every non-function kind. The spellings
    #: are the producer's own, *not* canonicalized: the signature detectors'
    #: cv- and scalar-equivalence predicates read raw spellings, so storing a
    #: canonical form would change what they decide. ``parameter_kinds`` holds
    #: one ``ParamKind`` value per parameter, ``""`` where the producer did not
    #: establish that parameter's kind. See ``model/semantic_ir_function_signature.py``.
    return_type_spelling: Fact[str] = _NOT_COLLECTED
    resolved_pack_index_return: Fact[str] = _NOT_COLLECTED
    parameter_type_spellings: Fact[tuple[str, ...]] = _NOT_COLLECTED
    resolved_pack_index_types: Fact[tuple[str | None, ...]] = _NOT_COLLECTED
    parameter_kinds: Fact[tuple[str, ...]] = _NOT_COLLECTED
    ref_qualifier: Fact[str] = _NOT_COLLECTED
    is_variadic: Fact[bool] = _NOT_COLLECTED
    #: A function's qualifiers (ADR-063 6B, function-qualifier cohort),
    #: ``NOT_COLLECTED`` for every non-function kind and wherever the producer
    #: did not capture the value.
    is_extern_c: Fact[bool] = _NOT_COLLECTED
    is_noexcept: Fact[bool] = _NOT_COLLECTED
    is_virtual: Fact[bool] = _NOT_COLLECTED
    is_explicit: Fact[bool] = _NOT_COLLECTED
    is_hidden_friend: Fact[bool] = _NOT_COLLECTED
    hidden_friend_owner: Fact[str] = _NOT_COLLECTED
    contract_attributes: Fact[tuple[str, ...]] = _NOT_COLLECTED
    exception_spec: Fact[str] = _NOT_COLLECTED
    vtable_index: Fact[int] = _NOT_COLLECTED
    is_override: Fact[bool] = _NOT_COLLECTED
    is_inline: Fact[bool] = _NOT_COLLECTED
    is_deleted: Fact[bool] = _NOT_COLLECTED
    deleted_from_dwarf: Fact[bool] = _NOT_COLLECTED
    #: Per-parameter facts (ADR-063 6B, parameter cohort), one entry per
    #: parameter: the names, the default expressions (``None`` where a
    #: parameter has none), the pointer depths, and the ``restrict``/
    #: ``va_list`` flags as ``"true"``/``"false"``, ``""`` where the producer
    #: did not establish that parameter's flag. Plus the return pointer depth.
    parameter_names: Fact[tuple[str, ...]] = _NOT_COLLECTED
    parameter_defaults: Fact[tuple[str | None, ...]] = _NOT_COLLECTED
    parameter_pointer_depths: Fact[tuple[int, ...]] = _NOT_COLLECTED
    parameter_restrict: Fact[tuple[str, ...]] = _NOT_COLLECTED
    parameter_va_list: Fact[tuple[str, ...]] = _NOT_COLLECTED
    return_pointer_depth: Fact[int] = _NOT_COLLECTED
    #: Function and variable declaration facts (ADR-063 6B, declaration-fact
    #: cohort): the deprecation as ``(message,)`` (``()`` when confirmed not
    #: deprecated), the ``AccessLevel`` value, and a variable's declared
    #: alignment in bits. Each keeps the status its producer gave the source
    #: ``Fact`` -- see ``model/semantic_ir_declaration_facts.py``.
    deprecated: Fact[tuple[str, ...]] = _NOT_COLLECTED
    access: Fact[str] = _NOT_COLLECTED
    declared_alignment_bits: Fact[int] = _NOT_COLLECTED
    #: Compiler-evaluated integer initializer of a constant.
    resolved_integer_value: Fact[int] = field(default=_NOT_COLLECTED, kw_only=True)
    #: Round-tripping decimal rendering of the exact, compiler-evaluated value.
    resolved_floating_value: Fact[str] = field(default=_NOT_COLLECTED, kw_only=True)
    #: The complete initialized byte vector of a supported character array.
    resolved_string_bytes: Fact[str] = field(default=_NOT_COLLECTED, kw_only=True)
    producer: str = ""
    #: Skip :meth:`__post_init__`'s shape validation. Only for an entity
    #: built by ``semantic_ir_function_signature.function_signature_entity``
    #: from a parsed declaration: the comparison projects every paired
    #: function, and that formula's output is pinned valid by
    #: ``tests/test_function_signature_cutover.py`` rather than rechecked per
    #: function. Every decoded or producer-built entity is validated.
    _trusted: InitVar[bool] = False

    def __post_init__(self, _trusted: bool = False) -> None:
        if _trusted:
            return
        # A usable fact must actually carry its declared value. These fields
        # are `Fact[str]`/`Fact[tuple[str, ...]]`, and their own docstrings
        # name the confirmed-absence spelling for each: `Fact.present(())`
        # for a non-template declaration, an empty tuple for no
        # CV-qualification. `Fact.present(None)` is legitimate in the general
        # `Fact` vocabulary (for a field whose `T` includes `None`) but not
        # for these three, and admitting it here would let
        # `resolved_fact_count` — and through it `canonical_entities()`'s
        # reduction and the hybrid merge's backfill — treat a value the
        # entity does not carry as usable evidence (Codex review).
        for name in _fact_field_names(type(self)):
            fact = getattr(self, name)
            if fact is _NOT_COLLECTED or not fact.is_present:
                continue
            value = fact.value
            if value is None:
                raise ValueError(
                    f"{name} is {fact.status.value} but carries no value; "
                    "confirmed absence is spelled with this field's own "
                    'empty value ("" or ()), never None'
                )
            if name in _INT_FACTS:
                # `bool` is an `int` subclass; a JSON `true` must not pass as 1.
                if isinstance(value, bool) or not isinstance(value, int):
                    raise ValueError(f"{name} must carry an int, got {value!r}")
            elif name in _BOOL_FACTS and not isinstance(value, bool):
                raise ValueError(f"{name} must carry a bool, got {value!r}")
        cv = self.cv_qualification
        # `is_present`, not `status is PRESENT`: `PARTIAL` is usable evidence
        # everywhere else in this IR (`Fact.is_present`,
        # `resolved_fact_count`, the hybrid merge's backfill), so checking
        # only `PRESENT` would accept a non-canonical ("volatile", "const")
        # from a partial fact while rejecting the identical present one --
        # two spellings of one qualification, which is what canonicalization
        # exists to prevent, and a false hybrid conflict when two backends
        # land on different ones (Codex review).
        if cv.is_present and cv.value is not None:
            canonical = canonical_cv_qualification(cv.value)
            if tuple(cv.value) != canonical:
                raise ValueError(
                    f"cv_qualification {tuple(cv.value)!r} is not canonical; "
                    f"expected {canonical!r} (see canonical_cv_qualification)"
                )

    def resolved_literal_value(self) -> tuple[str, str] | None:
        """Return the observation category and its display value."""
        if self.resolved_integer_value.is_present:
            return "integer", str(self.resolved_integer_value.value)
        floating = self.resolved_floating_value
        if floating.is_present and floating.value is not None:
            value = floating.value
            if value.startswith("bits:"):
                format_name, _, bits = value[5:].partition(":")
                if format_name and bits:
                    return f"floating-{format_name}", bits
            return "floating", value
        string = self.resolved_string_bytes
        if string.is_present and string.value is not None:
            return "string_array", "0x" + string.value
        return None

    def fact_items(self) -> tuple[tuple[str, Fact[Any]], ...]:
        """This entity's ``Fact``-typed fields as ``(name, fact)`` pairs, in
        declaration order.

        Every consumer that has to walk "each semantic fact" — the hybrid
        merge's backfill, the wire codec, a completeness check — walks this
        instead of restating the field list, so adding a field to this class
        cannot leave one of them silently ignoring it.
        """
        return tuple(
            (name, getattr(self, name)) for name in _fact_field_names(type(self))
        )

    def resolved_fact_count(self) -> int:
        """How many of this entity's facts carry usable evidence
        (``PRESENT``/``PARTIAL``, i.e. ``Fact.is_present``) — the ranking
        :meth:`SemanticIR.canonical_entities` reduces on. Projection facts
        (:data:`PROJECTION_FIELD_NAMES`) are not counted: they are never
        persisted, so counting them would let a fresh IR and its reloaded
        copy pick different winners."""
        count = 0
        for name in _fact_field_names(type(self)):
            if name in PROJECTION_FIELD_NAMES:
                continue
            fact = getattr(self, name)
            if fact is not _NOT_COLLECTED and fact.is_present:
                count += 1
        return count


@dataclass(frozen=True)
class SemanticIR:
    """Every canonicalized occurrence one extraction produced, keyed by
    :class:`~abicheck.model.occurrence.OccurrenceId`.

    ``frozen`` guards the binding, not the mapping: ``occurrences`` is
    typed as a read-only :class:`~collections.abc.Mapping` so a consumer
    cannot mutate it through this type, matching how every other model-layer
    collection in this codebase is handed out.
    """

    occurrences: Mapping[OccurrenceId, CanonicalEntity] = field(default_factory=dict)
    #: The snapshot's parsed declarations (``model/declaration_store.py``),
    #: or ``None`` for an IR a normalizer produced that no snapshot owns yet.
    #: ``AbiSnapshot`` attaches its store whenever it takes an IR, so a
    #: snapshot's IR is never unattached. Compared, never hashed.
    declarations: Declarations | None = field(default=None, hash=False)
    #: Whether ``occurrences`` is a real canonical projection. ``False`` for
    #: the IR of a snapshot no normalizer ran for (a pre-v38 document, a
    #: producer with no normalizer slice) -- an empty mapping there means
    #: "never computed", not "computed and found nothing".
    canonical: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.occurrences, FrozenMapping):
            object.__setattr__(self, "occurrences", FrozenMapping(self.occurrences))

    def attached(self, declarations: Declarations) -> SemanticIR:
        """This IR, owning *declarations* (the snapshot's store)."""
        if self.declarations is declarations:
            return self
        return SemanticIR(
            occurrences=self.occurrences,
            declarations=declarations,
            canonical=self.canonical,
        )

    def unattached(self) -> SemanticIR:
        """This IR's canonical occurrences with no declaration store.

        The same object on every call for one IR: ``AbiSnapshot.canonical_ir``
        reads through here, and the per-comparison memos (the function
        signature index, ``SemanticIRIndex``) key on the IR's identity --
        a fresh view per access made every one of them miss (``_project``
        ran 24 times and ``canonical_entities`` 57 times on one compare).
        Sound because both fields the view carries are immutable: a
        ``FrozenMapping`` and a ``bool`` on a frozen dataclass.
        """
        if self.declarations is None:
            return self
        view = self.__dict__.get("_unattached_view")
        if view is None:
            view = SemanticIR(occurrences=self.occurrences, canonical=self.canonical)
            object.__setattr__(self, "_unattached_view", view)
        return view

    def with_canonical(self, canonical_ir: SemanticIR | None) -> SemanticIR:
        """This IR's declarations under *canonical_ir*'s occurrences, or
        under none (``canonical=False``) when *canonical_ir* is ``None``."""
        if canonical_ir is None:
            return SemanticIR(declarations=self.declarations, canonical=False)
        return SemanticIR(
            occurrences=canonical_ir.occurrences,
            declarations=self.declarations,
            canonical=canonical_ir.canonical,
        )

    def occurrences_for(self, entity_id: EntityId) -> tuple[OccurrenceId, ...]:
        """Every occurrence key naming *entity_id*, in this IR's own order.

        More than one is the ordinary ODR-duplicate/incomplete-declaration
        case this IR exists to preserve, not an anomaly.
        """
        return tuple(occ for occ in self.occurrences if occ.entity_id == entity_id)

    def canonical_entities(self) -> dict[EntityId, CanonicalEntity]:
        """One entity per :class:`EntityId` — an explicit *reduction*, for a
        consumer that genuinely wants a single canonical view.

        The winner is the occurrence with the most ``PRESENT`` facts; ties
        break on :func:`~abicheck.model.occurrence.canonical_key` order, so
        the result never depends on insertion order (two IRs holding the
        same occurrences reduce identically regardless of how each was
        built).

        **Never the projection the legacy ``AbiSnapshot.functions``/
        ``types``/... fields are built from** — those keep one entry per
        occurrence, exactly as today's assembly already produces; routing
        them through this method would collapse an ODR-duplicate pair to
        one entry and lose the evidence ``occurrences`` exists to keep.
        """
        reduced: dict[EntityId, CanonicalEntity] | None = self.__dict__.get(
            "_canonical_entities"
        )
        if reduced is None:
            best: dict[EntityId, tuple[int, str, CanonicalEntity]] = {}
            for occ_id, entity in self.occurrences.items():
                rank = (-entity.resolved_fact_count(), canonical_key(occ_id))
                current = best.get(occ_id.entity_id)
                if current is None or rank < (current[0], current[1]):
                    best[occ_id.entity_id] = (rank[0], rank[1], entity)
            reduced = {entity_id: chosen for entity_id, (_, _, chosen) in best.items()}
            # Computed once per IR: it reads only `occurrences`, an immutable
            # mapping of frozen entities, and one compare asked for it ~35
            # times (every `SemanticIRIndex` over the same IR).
            object.__setattr__(self, "_canonical_entities", reduced)
        return dict(reduced)


def semantic_ir_conflict_key(occurrence_id: OccurrenceId, fact_name: str) -> str:
    """The ``AbiSnapshot.semantic_ir_conflicts`` key for *fact_name* on
    *occurrence_id*.

    Keyed on the *occurrence*, not the declaration, unlike
    ``fact_provenance``'s own ``func_fact_key``/``type_fact_key`` family:
    those name a declaration, which is correct for every legacy field the
    hybrid merge reconciles (none of which can have more than one matched
    pair per identity), but this IR's own matching explicitly allows two
    matched pairs to share one ``EntityId`` — two conflicts on the same fact
    name would then collide on one declaration-keyed string and the second
    would silently discard the first.
    """
    return _packed(canonical_key(occurrence_id), fact_name)


def renumber_conflict_keys(
    conflicts: dict[str, str],
    old_occurrence_ids: Iterable[OccurrenceId],
    new_semantic_ir: SemanticIR,
    rewrite_value: Callable[[str], str] = lambda value: value,
) -> None:
    """Re-key *conflicts* (``AbiSnapshot.semantic_ir_conflicts``) after its
    matching ``SemanticIR.occurrences`` keys were renumbered elsewhere
    (``qualified_name_segments.renumber_anonymous_closure_identities``,
    ADR-063 Phase 6 second slice, Codex review, PR #1001).

    Each conflict key is :func:`semantic_ir_conflict_key` — a
    length-prefixed packed string — that an in-place substring rewrite of
    an embedded closure/anonymous-marker (the same rewrite already correctly
    applied to ``CanonicalEntity.canonical_spelling`` and every legacy
    field) would corrupt: the outer length prefix would no longer match the
    rewritten text's real length, producing a string that equals neither
    the original key nor a freshly-recomputed one for the renumbered
    occurrence. This function instead recomputes each affected key fresh
    from the paired old/new :class:`~abicheck.model.occurrence.OccurrenceId`
    and the fact names *new_semantic_ir*'s own matching entity actually
    carries (:meth:`CanonicalEntity.fact_items` — the exhaustive set
    :func:`semantic_ir_conflict_key` is ever called with; see
    ``extract/semantic_ir_merge.py``, this dict's only writer).

    *rewrite_value* is applied to every matched conflict's own **value** —
    the ``repr()`` of the *discarded* backend's own spelling
    (``extract/semantic_ir_merge.py``'s only writer of this dict) can embed
    the identical closure/anonymous marker the *retained* spelling does
    (Codex review, PR #1001, second round): unlike the key, a value is
    plain free text with no packed-length encoding to corrupt, so it is
    safe to rewrite the ordinary way (the caller's own
    ``apply_anonymous_type_ordinals``-backed callable, matching how every
    other reachable string in the snapshot is rewritten). *rewrite_value*
    itself receives the **decoded** value, never the raw ``repr()`` text —
    :func:`_rewrite_conflict_value` below un-reprs it first and re-reprs
    the result (Codex review, PR #1001, fifth round): a value whose text
    contains an apostrophe makes Python's own ``repr()`` switch to
    double-quoting, and this walk's own marker-detection deliberately
    ignores text inside a double-quoted literal (so a real C++ NTTP string
    argument spelled like a marker is never corrupted) — rewriting the raw
    ``repr()`` text directly would therefore have that same protection
    silently swallow the *entire* value merely because ``repr()`` happened
    to quote it that way, not because it was ever a real string literal in
    the source. Applied whether or
    not the *key* itself changed — a third review round caught exactly the
    gap an earlier revision left: an occurrence whose own ``EntityId`` has
    no marker (so its key is unchanged) can still carry a conflicting
    ``canonical_spelling`` that names a *different*, marker-bearing type
    (e.g. a typedef aliasing a closure-parameterized template), so gating
    the value rewrite on "the key changed" skipped exactly the case that
    needed it. Defaults to a no-op so a caller with nothing to rewrite (or
    that intentionally wants only the keys moved) need not pass one.

    *old_occurrence_ids* must be ``new_semantic_ir.occurrences``'s own keys
    *before* they were rewritten, in the identical order (both built by
    iterating one dict, before and after its keys were replaced) — paired
    positionally. A no-op if the two sequences differ in length (a rare
    post-renumber key collision onto one entity: bail rather than guess a
    wrong correspondence, the same fail-closed posture this module's
    matching logic already takes elsewhere). Mutates *conflicts* in place;
    an entry whose key and rewritten value both come out unchanged
    contributes nothing (checked by equality, not identity, so this is safe
    to call whether or not the caller already knows which pairs changed).
    """
    old_ids = list(old_occurrence_ids)
    new_ids = list(new_semantic_ir.occurrences)
    if not conflicts or len(old_ids) != len(new_ids):
        return
    rewritten: dict[str, str] = {}
    stale_keys: list[str] = []
    for old_occ_id, new_occ_id in zip(old_ids, new_ids):
        entity = new_semantic_ir.occurrences.get(new_occ_id)
        if entity is None:
            continue
        for fact_name, _fact in entity.fact_items():
            old_key = semantic_ir_conflict_key(old_occ_id, fact_name)
            old_value = conflicts.get(old_key)
            if old_value is None:
                continue
            new_key = semantic_ir_conflict_key(new_occ_id, fact_name)
            new_value = _rewrite_conflict_value(old_value, rewrite_value)
            if new_key == old_key and new_value == old_value:
                continue
            stale_keys.append(old_key)
            rewritten[new_key] = new_value
    for key in stale_keys:
        del conflicts[key]
    conflicts.update(rewritten)


def conflict_value_strings(value: str) -> tuple[str, ...]:
    """Decode a ``semantic_ir_conflicts`` entry (``repr()`` of the discarded
    backend's own fact value -- the same shape :func:`_rewrite_conflict_value`
    decodes) and return the real string component(s) it carries, without
    re-encoding anything.

    For an ordinal-collection *preflight* only (Codex review, PR #1001,
    sixth round): a hybrid conflict's discarded spelling can be the ONLY
    place a closure/anonymous marker appears in a whole snapshot -- the
    *retained* occurrence and its ``OccurrenceId`` key may carry no marker
    at all, e.g. one backend resolved ``Wrapper<(lambda:x.h:20:4)>`` to a
    real type while the other's raw, unresolved spelling became the
    conflict value. ``qualified_name_segments.py``'s own preflight (what
    :func:`collect_anonymous_type_ordinals` assigns ordinals from) only
    scanned ``_LAMBDA_IDENTITY_FIELDS``' current values, never
    ``semantic_ir_conflicts`` -- so such a marker never got an ordinal,
    and :func:`renumber_conflict_keys`'s rewrite silently left it in raw
    ``:line:col`` form forever, permanently out of step with everything
    else that *did* get renumbered.

    Returns an empty tuple for anything that doesn't literal-eval to one of
    the two known shapes (a ``str``, or a ``tuple[str, ...]``) -- same
    fail-closed posture as :func:`_rewrite_conflict_value`: this dict's
    contract is "some backend's own discarded fact value", and a shape this
    function doesn't recognize contributes nothing to the ordinal map
    rather than risk guessing wrong.
    """
    try:
        decoded = ast.literal_eval(value)
    except (ValueError, SyntaxError):
        return ()
    if isinstance(decoded, str):
        return (decoded,)
    if isinstance(decoded, tuple) and all(isinstance(item, str) for item in decoded):
        return decoded
    return ()


def _rewrite_conflict_value(value: str, rewrite: Callable[[str], str]) -> str:
    """Decode *value* (a ``semantic_ir_conflicts`` entry — ``repr()`` of the
    discarded backend's own fact value: a ``str`` for ``canonical_spelling``,
    a ``tuple[str, ...]`` for ``template_arguments``/``cv_qualification`` —
    ``extract/semantic_ir_merge.py``'s ``_merge_entity`` is the only
    writer), apply *rewrite* to each real string component, and re-encode.

    Decoding first is necessary, not cosmetic (Codex review, PR #1001, fifth
    round): *rewrite*'s own marker-detection deliberately skips text inside
    a double-quoted string literal, so a real C++ NTTP string argument
    spelled like a marker is never corrupted — but ``repr()`` itself
    switches to double-quoting whenever the underlying text contains a
    single quote, which has nothing to do with the source language at all.
    Rewriting the raw ``repr()`` text directly would let that same
    protection misfire on ``repr()``'s own quoting choice, silently leaving
    a value with an apostrophe in it (a string template argument, a header
    basename) permanently unrenumbered.

    Falls back to leaving *value* untouched for anything that doesn't
    literal-eval to one of the two shapes above — this dict's contract is
    "some backend's own discarded fact value", not an arbitrary string, so
    anything else means this function's own assumption about the writer no
    longer holds, and guessing at a rewrite would risk corrupting a value
    it doesn't actually understand.
    """
    try:
        decoded = ast.literal_eval(value)
    except (ValueError, SyntaxError):
        return value
    if isinstance(decoded, str):
        return repr(rewrite(decoded))
    if isinstance(decoded, tuple) and all(isinstance(item, str) for item in decoded):
        return repr(tuple(rewrite(item) for item in decoded))
    return value
