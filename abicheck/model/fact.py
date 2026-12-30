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

"""``Fact[T]`` — one representation of "do we know this, and how" (ADR-063 D2/Phase 0).

A detector must not be able to observe a field's *value* without first
observing its *availability*. Before this type, availability was folded
into the value itself — ``None``, ``[]``, or a boolean reliability flag all
had to mean both "confirmed absent/false" and "not collected", and a
detector reading the raw field could not tell which. ``Fact[T]`` makes
that distinction a first-class part of the type instead of a convention a
reader has to already know about.

``Fact[T]`` has three fields, not two: ``status``, ``value``, and
``diagnostics``. A two-field design (status + value) cannot hold a
diagnostic without either violating the declared ``T`` or silently
dropping it — ``diagnostics`` is where a producer records *why* (e.g.
"depth capped at headers-only") without that becoming a smuggled value.

There is deliberately no ``Fact.absent_confirmed()``: per ``FactStatus.
PRESENT``'s own meaning, a confirmed absence is ``PRESENT`` carrying an
empty/``None`` value — ``Fact.present(None)``/``Fact.present([])`` — not a
distinct status. That is the *one* legitimate way to spell "present,
empty"; a bare sentinel construction a reader could mistake for "not
collected" is not offered.

``producer`` (ADR-063 Phase 6 / T9, duplication-and-convergence-assessment
Phase 6 item 4) is the fourth field: which backend actually asserted this
particular ``Fact``, when that is known. It exists to close a gap
``FactStatus`` alone cannot: two different *reasons* a fact reads
``NOT_COLLECTED``/``UNSUPPORTED`` are otherwise indistinguishable from the
status alone — "this producer was never invoked for this artifact" (a
run-shape fact, says nothing about the producer's own capability) versus
"this producer exists and ran, but structurally cannot express this
family at all" (a producer-capability fact, true on every future run of
the same producer too). ``Fact.unsupported(..., producer=...)`` is how a
producer that *knows* it never captures a given family states that
explicitly and per-record, rather than leaving every record's sibling to
fall back to the ambiguous default a public dataclass constructor
resolves an omitted field to (see ``bridge_legacy_and_fact`` — an omitted
field and an ``UNSUPPORTED``-from-producer-incapability field must not
collapse onto the same status, because a caller constructing the same
dataclass by hand for a test or through the typed API legitimately means
something else entirely by omitting the field: see
``compare/vtable_evidence.py``'s own account of the PDB vtable
fabrication this closes). ``producer=None`` (the default) means exactly
what it always meant before this field existed: no per-fact producer
attribution recorded, which is the overwhelming majority of existing
``Fact[...]`` construction sites and stays behaviorally unchanged.
``producer`` is not itself a *scope* or *completeness* claim — see this
field's own real caller in ``pdb_model.py`` for the one family (record
vtable evidence) this closes today, and T9's own tracked scope in
``docs/contribute/plans/duplication-and-convergence-assessment.md``
(Phase 6 item 4) for what remains open: the observed-vs-inferred axis and
the positive-observation-vs-completeness axis for fields where a
producer's own per-translation-unit coverage (not its blanket capability)
is what's ambiguous — e.g. DWARF's own ``Fact.present([])`` for a class
whose virtuals live in a TU only the *other* side's debug info covers,
which ``producer`` alone cannot resolve (the producer genuinely can
express the family; the gap is per-TU completeness, not per-producer
capability).
"""

from __future__ import annotations

import copy
import sys
from dataclasses import dataclass, field, fields as dataclass_fields, replace
from enum import Enum
from typing import Any, Generic, TypeVar

from .abi_fundamental import AbiFundamental
from .availability import FactStatus
from .slot_state import bound_slot_state

__all__ = [
    "Fact",
    "RetiredBridgeField",
    "legacy_view",
    "retire_bridge_fields",
    "set_legacy_field",
    "replace_with_fact_sync",
    "resolved_fact_value",
    "sync_present_facts",
]

T = TypeVar("T")


def resolved_fact_value(fact: Fact[T] | None, default: T) -> T:
    """``fact.value`` when present, else *default* -- narrows a ``Fact[T] |
    None``-typed dataclass field (``RecordType.bases_fact`` and its
    siblings) the way every ADR-063 Phase 0 migrated reader needs to.

    The declared type is ``Fact[T] | None`` only because of the direct-
    construction compatibility bridge (see :func:`bridge_legacy_and_fact`'s
    own docstring): ``None`` means "the caller passed nothing and
    ``__post_init__`` hasn't resolved it yet", which is never true for an
    already-constructed ``RecordType``/``Param`` -- but mypy cannot see
    that invariant across instances, so every call site needs the same
    narrowing. This is that one, shared, audited narrowing, not a second
    per-callsite ``is None`` check that could drift.

    **This is not a general-purpose "detector-safe" unwrap** -- see
    :meth:`Fact.value_or`'s own docstring for why collapsing "not
    collected" and "confirmed empty" to one default is unsafe for an
    arbitrary detection decision. It is safe for exactly the five fields
    this phase converted (``bases``/``virtual_bases``/``vtable``/
    ``vptr_offset_bits``/``is_va_list``), because ``bridge_legacy_and_fact``
    establishes a *provable* invariant for those specific fields: the
    retained legacy field already equals
    ``resolved_fact_value(rec.bases_fact, [])`` for every constructed
    instance, so this is a pure re-spelling of the value a direct read
    would already have returned -- representation-only, not a new
    availability collapse. A reader that wants genuine per-status handling
    (Phase 5's job) still matches on ``fact.status`` directly instead of
    calling this.
    """
    if fact is None:
        return default
    return fact.value_or(default)


class _Omitted:
    """A unique marker object, never equal to any real field value by identity.

    Used as a dataclass field's own default (via ``cast()`` to that field's
    real type, so the declared type never widens) to distinguish "caller
    never touched this field" from "caller explicitly passed the value that
    happens to be the field's normal resting value" (``False``, ``[]``,
    ``None``) — see the owning dataclass's own ``__post_init__`` for the
    bridge that resolves this against the field's ``Fact[T]`` sibling.
    """

    __slots__ = ()


def bridge_legacy_and_fact(
    legacy: T, explicit_fact: Fact[T] | None, omitted: T, normalized_default: T
) -> tuple[T, Fact[T]]:
    """Resolve a legacy-field/``Fact[T]``-sibling compatibility bridge.

    Called from an owning dataclass's ``__post_init__`` for one field pair.
    ``legacy`` is the field's value as constructed (either a real value, or
    ``omitted`` — the field's own private sentinel, identity-compared, if the
    caller never supplied it). ``explicit_fact`` is the sibling ``Fact[T]``
    field's value (``None`` if the caller didn't supply that either).

    Whichever of the two the caller actually supplied is authoritative and
    is written back to *both* representations, so they cannot disagree
    afterward: an explicit ``Fact[T]`` (even one asserting no evidence, and
    even alongside a legacy value that looks inconsistent with it — the
    caller's stated availability is trusted over a value that may itself be
    stale/placeholder) overwrites the legacy field; a genuinely-omitted
    legacy field with no explicit ``Fact[T]`` backfills to
    ``Fact.not_collected()``; an explicitly-supplied legacy value with no
    competing ``Fact[T]`` backfills to ``Fact.present(legacy)``.

    This is deliberately *not* "whichever value looks newer" — there is no
    such signal available here, by construction. ``dataclasses.replace(obj,
    legacy=new_value)`` re-invokes this same ``__init__`` path with *every*
    field of ``obj``, including its own already-resolved
    ``explicit_fact`` sibling carried forward unchanged, which is
    indistinguishable, from inside ``__post_init__``, from a fresh
    construction genuinely supplying both fields together (Codex review,
    both directions independently confirmed against real repros: trusting
    the Fact unconditionally silently reverts an ordinary
    ``replace(obj, bases=new)`` caller's update; trusting the *legacy* value
    on disagreement instead silently discards an explicit
    ``RecordType(bases=["old"], bases_fact=Fact.not_collected())`` construction's
    stated availability). Neither direction can be made safe by inference
    alone — this function does not attempt to guess.

    **Use :func:`replace_with_fact_sync` instead of a raw
    ``dataclasses.replace()`` call for any of these fields.** It closes the
    gap the un-decidable case above cannot: for a legacy field named in the
    update whose ``Fact[T]`` sibling isn't *also* explicitly given, it
    derives ``Fact.present(new_value)`` and passes both into ``replace()``,
    so the two representations cannot drift out of sync at the one call
    site capable of keeping them honest — the one making the change.

    **A second, related trap this function cannot see either (Codex
    review, confirmed to already reproduce identically on ``bases`` — not
    something a later conversion introduces): plain post-construction
    attribute mutation.** ``record.is_final = True`` (or ``record.bases =
    [...]``) never re-invokes ``__post_init__`` at all — this bridge only
    runs at construction time, so the sibling ``Fact[T]`` is never
    re-derived, and the pair is left holding the *new* legacy value beside
    the *stale* fact. Both directions of the earlier gap are true again for
    the identical reason: the pair is now internally inconsistent, and
    ``encode_fact_fields``/``decode_fact`` (``storage/fact_codec.py``) trust
    the ``Fact[T]`` sibling over the legacy field on the next
    encode-then-decode round trip, silently reverting the mutation.
    ``replace_with_fact_sync`` does not help here — it only wraps
    ``dataclasses.replace()`` calls, not attribute assignment. The five
    Phase 0 fields are guarded mechanically since ADR-063 Phase 10
    (:class:`RetiredBridgeField` raises on assignment); for every other
    bridged field there is no such guard yet, so treat it
    (anything with a ``<field>_fact`` sibling) as effectively immutable
    after construction — build a fresh instance (or use
    ``replace_with_fact_sync``) instead of assigning to it directly.
    """
    if explicit_fact is not None:
        value = (
            explicit_fact.value
            if explicit_fact.value is not None
            else normalized_default
        )
        return value, explicit_fact
    if legacy is omitted:
        return normalized_default, Fact.not_collected()
    return legacy, Fact.present(legacy)


def legacy_view(fact: Fact[T] | None, default: T) -> T:
    """The value a retired legacy bridge field reads as: exactly what
    :func:`bridge_legacy_and_fact` used to store in it (the fact's value when
    it carries one, else *default*). One representation is stored -- the
    ``Fact`` -- and this is only its derived projection."""
    if fact is None or fact.value is None:
        # A fresh copy: the default is shared by every instance's view, so
        # handing it out directly would let one caller's mutation leak into
        # every other record that omitted the field.
        return copy.copy(default)
    return fact.value


class RetiredBridgeField:
    """ADR-063 Phase 10: what a legacy bridge field becomes once its
    ``<name>_fact`` sibling is the only stored representation.

    The name stays a constructor argument (a dataclass ``InitVar``, so every
    ``RecordType(bases=...)``/``dataclasses.replace`` call keeps working) and a
    read-only view (:func:`legacy_view`) for serialization and ``replace``.
    Assignment raises: a mutated legacy value next to a stale fact was the one
    trap :func:`bridge_legacy_and_fact` could not guard. Detectors read the
    fact (the ``fact-field-readers`` gate still enforces it).
    """

    __slots__ = ("_default", "_fact_attr", "_name")

    def __init__(self, name: str, default: object) -> None:
        self._name = name
        self._fact_attr = f"{name}_fact"
        self._default = default

    def __get__(self, obj: object, objtype: type | None = None) -> Any:  # noqa: ARG002 -- descriptor protocol
        if obj is None:
            return self
        return legacy_view(getattr(obj, self._fact_attr), self._default)

    def __set__(self, obj: object, value: object) -> None:  # noqa: ARG002 -- descriptor protocol
        raise AttributeError(
            f"{type(obj).__name__}.{self._name} is a read-only view of "
            f"{self._fact_attr}; build a new instance or use "
            "replace_with_fact_sync()"
        )


def retire_bridge_fields(cls: type, defaults: dict[str, object]) -> None:
    """Install :class:`RetiredBridgeField` views on *cls* for each name in
    *defaults* (each an ``InitVar`` of the dataclass), and record their names
    as ``__retired_bridge_fields__``: the snapshot encoder writes each view in
    its historical position, per concrete class, so the document is identical
    to the one written while they were stored fields."""
    declared = cls.__dataclass_fields__  # type: ignore[attr-defined]
    stored = {f.name for f in dataclass_fields(cls)}
    for name, default in defaults.items():
        if name not in declared or name in stored:
            raise TypeError(f"{cls.__name__}.{name} must be an InitVar to retire")
        setattr(cls, name, RetiredBridgeField(name, default))
    cls.__retired_bridge_fields__ = frozenset(defaults)  # type: ignore[attr-defined]


def set_legacy_field(obj: object, name: str, value: object) -> None:
    """Assign a legacy bridge field -- a no-op for a retired one (ADR-063
    Phase 10), whose read-only view already follows its fact."""
    if name not in getattr(type(obj), "__retired_bridge_fields__", ()):
        setattr(obj, name, value)


def replace_with_fact_sync(obj: T, **updates: object) -> T:
    """``dataclasses.replace(obj, **updates)``, safe for ``Fact[T]``-bridged fields.

    See :func:`bridge_legacy_and_fact`'s docstring for why a raw
    ``dataclasses.replace()`` call is unsafe whenever ``updates`` touches a
    legacy field with a ``<field>_fact`` sibling but not the sibling itself:
    ``__post_init__`` cannot tell the old, carried-forward sibling apart
    from a fresh, deliberate one, and it must resolve that ambiguity in
    *some* direction — the one this bridge picks is "trust an explicit
    Fact", which means the stale sibling silently wins and the caller's
    update to the legacy field is lost.

    This wrapper closes that gap for exactly this call site — the one
    place a caller's actual intent (updating the legacy field's real value)
    is still known — without changing the bridge's own inference rule
    anywhere else: for every keyword in ``updates`` naming a legacy field
    that has a ``<field>_fact`` attribute on ``obj`` and whose sibling
    ``<field>_fact`` is *not itself* also present in ``updates``, it derives
    ``Fact.present(value)`` and adds it to the call — so the two
    representations are supplied together and cannot disagree. A caller
    that already knows the fact it wants (e.g. downgrading to
    ``Fact.not_collected()``) still passes ``<field>_fact=`` explicitly, and
    that explicit value is never second-guessed here.
    """
    resolved = dict(updates)
    for name, value in updates.items():
        fact_name = f"{name}_fact"
        if fact_name in resolved or not hasattr(obj, fact_name):
            continue
        resolved[fact_name] = Fact.present(value)
    return replace(obj, **resolved)  # type: ignore[type-var]


def sync_present_facts(obj: object, *field_names: str) -> None:
    """In place: set ``<name>_fact = Fact.present(getattr(obj, name))`` for
    each *field_names* on *obj* (a mutable, non-frozen dataclass).

    For the shape ``replace_with_fact_sync`` doesn't cover: a parser that
    mutates a legacy field via plain attribute assignment across several
    statements (not one ``dataclasses.replace(...)`` call), where
    ``__post_init__`` already ran and so cannot re-derive the ``Fact[...]``
    sibling itself (ADR-063 Phase 5 -- see ``elf_metadata._parse_dynamic``/
    ``pe_metadata._parse``/``macho_metadata.parse_macho_metadata`` for real
    call sites, one per binary-format case-(b) batch).
    """
    for name in field_names:
        setattr(obj, f"{name}_fact", Fact.present(getattr(obj, name)))


#: ``True`` and the empty value of one of these are immutable constants.
_SHAREABLE_VALUE_TYPES = (type(None), bool, tuple, str)
#: Bounded because ``producer``, a diagnostic and a type's ABI are open sets; in
#: practice a few backends, reasons and fundamental types.
_FLYWEIGHT_LIMIT = 4096
_FLYWEIGHT: dict[tuple[object, ...], Fact[Any]] = {}
#: ``Fact.present(v)`` for ``v`` in ``True``/``False``/``None`` and
#: the argument-less ``not_collected()``/``unsupported()``/``not_applicable()``
#: (no diagnostics or producer): each the very
#: instance ``Fact._make`` shares, filled on first use.
_PRESENT_CONSTANTS: dict[object, Fact[Any]] = {}
_VALUELESS_CONSTANTS: dict[FactStatus, Fact[Any]] = {}
#: ``Fact.present(member)`` for an enum member, keyed ``(type, member name)``;
#: bounded by the number of enum members in the codebase.
_PRESENT_ENUM: dict[tuple[type, str], Fact[Any]] = {}


@bound_slot_state
@dataclass(frozen=True, slots=True)
class Fact(Generic[T]):
    """A value paired with why we do or don't have it.

    ``value_or(default)`` is **not** a detector-safe way to read this — it
    is reserved for non-semantic presentation code (a report renderer
    choosing a display fallback), where collapsing "not collected" and
    "confirmed absent" into the same rendered text is an acceptable UI
    simplification, not a detection decision. ``old.vtable_fact.value_or([])
    != new.vtable_fact.value_or([])`` reintroduces, by a different
    spelling, the exact ambiguity this type exists to make unrepresentable.
    A detector reads a ``Fact[...]``-typed field only by inspecting
    ``.status`` (typically via a full ``match``/``if`` over every
    ``FactStatus`` member).

    ``__bool__`` is defined to raise: plain absence of ``__bool__`` would
    leave every instance truthy regardless of status, silently defeating
    the no-implicit-truthiness invariant this type exists to enforce.

    ``__eq__``/``__ne__`` are **not** overridden — they stay the ordinary,
    dataclass-generated structural comparison. ``Fact[T]`` is itself a
    field on ``RecordType``/``Param``/every other fact-bearing dataclass; a
    raising ``__eq__`` on a *field* would poison the *containing*
    dataclass's own generated ``__eq__`` the instant comparison reaches
    that field, so two otherwise-identical ``RecordType`` instances would
    raise on an ordinary equality check instead of comparing. The guard
    against comparing two ``Fact[...]`` values directly *inside detector
    logic* (rather than unwrapping first) is a static check, not a runtime
    one — see ``scripts/check_ai_readiness.py``'s ``fact-detector-misuse``
    check.
    """

    status: FactStatus
    value: T | None = None
    diagnostics: tuple[str, ...] = field(default_factory=tuple)
    #: Which backend asserted this fact, when known (one of
    #: ``model.fact_registry_schema.KNOWN_PRODUCING_BACKENDS``, e.g.
    #: ``"pdb"``/``"dwarf"``/``"castxml"``) — see this class's own
    #: docstring, "producer", for why this exists and what it does not
    #: attempt to answer. ``None`` (the default) means no per-fact producer
    #: attribution was recorded, unchanged from before this field existed.
    producer: str | None = field(default=None, kw_only=True)

    def __bool__(self) -> bool:
        raise TypeError(
            "Fact[T] has no truth value — read .is_present or .value_or(...)"
        )

    @property
    def is_present(self) -> bool:
        """``True`` for ``PRESENT``/``PARTIAL`` — usable evidence exists."""
        return self.status in (FactStatus.PRESENT, FactStatus.PARTIAL)

    def value_or(self, default: T) -> T:
        """Read the value, or ``default`` if not present. Not detector-safe.

        See the class docstring: reserved for presentation code, never for
        a detection decision — collapsing "not collected" and "confirmed
        absent/empty" to the same default is exactly the ambiguity
        ``Fact[T]`` exists to make unrepresentable in detector logic.
        """
        if self.is_present and self.value is not None:
            return self.value
        if self.is_present:
            # PRESENT/PARTIAL with a legitimately-None/empty value: the
            # caller-supplied value *is* T here (e.g. a confirmed-empty
            # list), so returning it (rather than `default`) is correct.
            return self.value  # type: ignore[return-value]
        return default

    @classmethod
    def _make(
        cls,
        status: FactStatus,
        value: T | None,
        diagnostics: tuple[str, ...],
        producer: str | None,
    ) -> Fact[T]:
        """Construct a fact, sharing one instance per common valueless shape.

        ``Fact`` is frozen and slotted, so an instance is never mutated and
        two equal instances are interchangeable. A oneDAL-scale snapshot
        holds ~287k facts with only ~8k distinct contents -- ``present(False)``,
        ``not_collected()``, ``present(())``... -- so the common shapes
        (no diagnostics; value ``None``, a ``bool``, or ``()``) are served
        from one table instead of allocated per call. Keyed on the value's
        type as well as the value, since ``False == 0`` and ``True == 1``.

        So are ``present("")``, a valueless fact with its reasons, and the ABI
        of a fundamental type: oneMKL's 256k parameters have 12 of those.
        """
        kind = type(value)
        if (value is None or not diagnostics) and (
            kind is AbiFundamental
            or (kind in _SHAREABLE_VALUE_TYPES and (value is True or not value))
        ):
            key = (cls, status, kind, value, diagnostics, producer)
            shared = _FLYWEIGHT.get(key)
            if shared is None:
                if producer is not None:
                    producer = sys.intern(producer)
                shared = cls(
                    status=status,
                    value=value,
                    diagnostics=diagnostics,
                    producer=producer,
                )
                if len(_FLYWEIGHT) < _FLYWEIGHT_LIMIT:
                    _FLYWEIGHT[key] = shared
            return shared
        return cls(
            status=status, value=value, diagnostics=diagnostics, producer=producer
        )

    @classmethod
    def present(
        cls, value: T, *diagnostics: str, producer: str | None = None
    ) -> Fact[T]:
        """Usable evidence — including a confirmed-empty/None value."""
        # Fast path for the constants every declaration's legacy/fact bridge
        # asks for (``present(False)``, ``present(None)``...): the same shared
        # instance ``_make`` hands out, without building its lookup key --
        # two per ``Param``, a dozen per ``Function``, millions per large
        # snapshot.
        if (
            cls is Fact
            and not diagnostics
            and producer is None
            and (value is None or value is True or value is False)
        ):
            shared = _PRESENT_CONSTANTS.get(value)
            if shared is None:
                shared = _PRESENT_CONSTANTS[value] = cls._make(
                    FactStatus.PRESENT, value, (), None
                )
            return shared
        if (
            cls is Fact
            and not diagnostics
            and producer is None
            and isinstance(value, Enum)
        ):
            # An enum member is an immutable singleton, so one shared fact per
            # member is as safe as the ``bool`` constants above. Keyed on the
            # type too: members of two ``StrEnum``s with one string value
            # compare equal. By *name*, never the member itself: an enum
            # overriding ``__eq__`` without ``__hash__`` is unhashable.
            key = (type(value), value.name)
            shared = _PRESENT_ENUM.get(key)
            if shared is None:
                shared = _PRESENT_ENUM[key] = cls(
                    status=FactStatus.PRESENT,
                    value=value,
                    diagnostics=(),
                    producer=None,
                )
            return shared
        return cls._make(FactStatus.PRESENT, value, diagnostics, producer)

    @classmethod
    def partial(
        cls, value: T, *diagnostics: str, producer: str | None = None
    ) -> Fact[T]:
        """Usable evidence covering only part of the requested scope."""
        return cls._make(FactStatus.PARTIAL, value, diagnostics, producer)

    @classmethod
    def not_collected(cls, *diagnostics: str, producer: str | None = None) -> Fact[T]:
        """The producer was never invoked for this family."""
        if cls is Fact and not diagnostics and producer is None:
            return _valueless_constant(FactStatus.NOT_COLLECTED)
        return cls._make(FactStatus.NOT_COLLECTED, None, diagnostics, producer)

    @classmethod
    def unsupported(cls, *diagnostics: str, producer: str | None = None) -> Fact[T]:
        """This producer cannot express this family at all."""
        if cls is Fact and not diagnostics and producer is None:
            return _valueless_constant(FactStatus.UNSUPPORTED)
        return cls._make(FactStatus.UNSUPPORTED, None, diagnostics, producer)

    @classmethod
    def failed(
        cls, reason: str, *more_diagnostics: str, producer: str | None = None
    ) -> Fact[T]:
        """The producer was invoked and errored."""
        return cls._make(FactStatus.FAILED, None, (reason, *more_diagnostics), producer)

    @classmethod
    def not_applicable(cls, *diagnostics: str, producer: str | None = None) -> Fact[T]:
        """The family is meaningless for this artifact kind."""
        if cls is Fact and not diagnostics and producer is None:
            return _valueless_constant(FactStatus.NOT_APPLICABLE)
        return cls._make(FactStatus.NOT_APPLICABLE, None, diagnostics, producer)


def fact_confirmed_true(fact: Fact[bool | None] | None) -> bool:
    """Whether *fact* is a confirmed-complete, positively-``True`` reading.

    Shared by "alternate conclusive trait" fallbacks (e.g. a confirmed
    ``is_standard_layout``/``is_trivially_copyable`` as independent proof a
    record owns no vtable — see ``diff_layout._check_vptr_introduced`` /
    ``diff_vtable_layout._is_polymorphic``). Only a ``PRESENT`` status with
    value ``True`` is trusted; anything else (``None``, not collected,
    partial, or a confirmed ``False``/``None`` value) is not — a confirmed
    ``False`` says nothing either way about the question these callers ask,
    so it must not be conflated with "no evidence".
    """
    return fact is not None and fact.status is FactStatus.PRESENT and fact.value is True


def _valueless_constant(status: FactStatus) -> Fact[Any]:
    """The shared argument-less fact for a valueless *status* -- the same
    instance ``Fact._make`` hands out, without building its lookup key."""
    shared = _VALUELESS_CONSTANTS.get(status)
    if shared is None:
        shared = _VALUELESS_CONSTANTS[status] = Fact._make(status, None, (), None)
    return shared
